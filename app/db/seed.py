"""Idempotent demo dataset so the product can be reviewed end to end.

The demo catalog is intentionally *static* and only exposed to the public
catalog when the client asks for it with ``?demo=true``. Both demo businesses
belong to merchant accounts flagged with ``is_demo=True`` so the panel stays
read-only while still showing a complete story: offers, QR reservations,
loyalty movements and the last-7-days analytics.
"""

import logging
import os
import random
from datetime import timedelta

from sqlalchemy import func, select

from app.core.security import hash_password
from app.db.base import utcnow
from app.db.session import SessionLocal
from app.models import (
    Branch,
    Business,
    CommercialConfig,
    Customer,
    LoyaltyAccount,
    Offer,
    OfferView,
    Plan,
    PointsMovement,
    Reservation,
    Reward,
    Subscription,
    SuperAdmin,
    User,
)

logger = logging.getLogger("baaux.seed")

DEMO_EMAIL = "demo@baaux.app"
SECOND_EMAIL = "chelo@baaux.app"
DEMO_PASSWORD = "demo1234"
DEMO_CUSTOMER_EMAIL = "cliente.demo@baaux.app"
DEMO_EXPIRES_DAYS = 60
DEMO_PICKUP_WINDOW_HOURS = 2

# Offers that make up the demo catalog. ``fresh_hours`` moves the expiry
# forward on every boot when the offer has already expired, keeping the demo
# usable without duplicating rows. ``fresh_hours=None`` is intentionally kept
# expired (or sold out) so the "Vencidas"/"Agotadas" filters have content.
DEMO_OFFERS: list[dict] = [
    # Frutería La Huerta
    dict(
        business=DEMO_EMAIL,
        key="mango-ataulfo",
        title="Mango Ataulfo de temporada · 2 kg",
        description=(
            "Caja de 2 kg de mango ataulfo, dulce y en su punto exacto. "
            "Ideal para agua fresca, postres o para comer al momento."
        ),
        category="Frutas",
        image_url="/demo/mango.svg",
        price=4500,
        original=7000,
        stock=24,
        expires_hours=36,
        fresh_hours=36,
        pickup_note="Recoge hoy de 9:00 a 19:00 en el mostrador principal.",
        views=186,
        max_per_customer=3,
    ),
    dict(
        business=DEMO_EMAIL,
        key="fresas-charola",
        title="Fresas frescas · charola de 500 g",
        description="Fresas seleccionadas del día, dulces y firmes. Últimas charolas de la cosecha.",
        category="Frutas",
        image_url="/demo/fruta.svg",
        price=3500,
        original=6000,
        stock=18,
        expires_hours=30,
        fresh_hours=30,
        pickup_note="Pasa por ellas antes de las 18:00.",
        views=132,
        max_per_customer=3,
    ),
    dict(
        business=DEMO_EMAIL,
        key="aguacate-hass",
        title="Aguacate Hass · 1 kg",
        description="Aguacate Hass en su punto, listo para guacamole. Lote limitado del mercado.",
        category="Frutas",
        image_url="/demo/fruta.svg",
        price=4800,
        original=7500,
        stock=10,
        expires_hours=48,
        fresh_hours=48,
        pickup_note="Te lo separamos en caja lista para llevar.",
        views=98,
    ),
    dict(
        business=DEMO_EMAIL,
        key="platano-dominico",
        title="Plátano dominico · mano de 5 piezas",
        description="Plátano maduro para licuados y postres. Precio de liquidación por cierre de caja.",
        category="Frutas",
        image_url="/demo/fruta.svg",
        price=1500,
        original=2500,
        stock=30,
        expires_hours=20,
        fresh_hours=20,
        pickup_note="Disponible hasta agotar existencia.",
        views=71,
    ),
    dict(
        business=DEMO_EMAIL,
        key="naranja-jugo",
        title="Naranja de jugo · 3 kg",
        description="Naranja dulce para jugo recién exprimido. Esta oferta ya se agotó.",
        category="Frutas",
        image_url="/demo/fruta.svg",
        price=3000,
        original=4500,
        stock=0,
        expires_hours=40,
        fresh_hours=40,
        pickup_note="Recoge en el mostrador.",
        views=63,
    ),
    dict(
        business=DEMO_EMAIL,
        key="jitomate-saladet",
        title="Jitomate saladet · 1 kg",
        description="Jitomate de campo para salsa. Oferta de la semana pasada.",
        category="Verduras",
        image_url="/demo/fruta.svg",
        price=1800,
        original=3000,
        stock=15,
        expires_hours=-24,
        fresh_hours=None,
        pickup_note="Recoge en tienda.",
        views=39,
    ),
    dict(
        business=DEMO_EMAIL,
        key="bowl-frutas",
        title="Bowl de fruta picada · 750 g",
        description=(
            "Mango, melón, piña y fresas picados al momento. Listo para llevar "
            "al trabajo o para compartir en casa."
        ),
        category="Frutas",
        image_url="/demo/comida.svg",
        price=3900,
        original=5500,
        stock=14,
        expires_hours=10,
        fresh_hours=10,
        pickup_note="Pídelo en el mostrador y te lo entregamos al momento.",
        views=88,
    ),
    dict(
        business=DEMO_EMAIL,
        key="coctel-frutas",
        title="Coctel de frutas grande · 1 L",
        description="Coctel de frutas con chamoy y limón, preparado con fruta de temporada.",
        category="Frutas",
        image_url="/demo/comida.svg",
        price=2900,
        original=4200,
        stock=16,
        expires_hours=8,
        fresh_hours=8,
        pickup_note="Recoge antes de las 19:00.",
        views=64,
    ),
    # Abarrotes Doña Chelo
    dict(
        business=SECOND_EMAIL,
        key="pan-dulce-tanda",
        title="Pan dulce del día · charola surtida",
        description="Charola con 8 piezas surtidas: conchas, cuernitos y polvorones horneados esta mañana.",
        category="Panadería",
        image_url="/demo/pan.svg",
        price=3500,
        original=5000,
        stock=12,
        expires_hours=12,
        fresh_hours=12,
        pickup_note="Recoge antes de las 20:00.",
        views=144,
    ),
    dict(
        business=SECOND_EMAIL,
        key="leche-entera",
        title="Leche entera 1 L · 2 piezas",
        description="Paquete de dos litros de leche entera con fecha próxima. Bien fría y en buen estado.",
        category="Lácteos",
        image_url="/demo/comida.svg",
        price=3600,
        original=5200,
        stock=10,
        expires_hours=36,
        fresh_hours=36,
        pickup_note="Pasa por la caja con tu código.",
        views=59,
    ),
    dict(
        business=SECOND_EMAIL,
        key="huevo-doce",
        title="Huevo blanco · 12 piezas",
        description="Docena de huevo blanco de granja local. Lote con empaque ligeramente dañado.",
        category="Básicos",
        image_url="/demo/comida.svg",
        price=3200,
        original=4200,
        stock=8,
        expires_hours=50,
        fresh_hours=50,
        pickup_note="Recoge en mostrador.",
        views=48,
    ),
    dict(
        business=SECOND_EMAIL,
        key="conchas-frescas",
        title="Conchas recién hechas · 6 piezas",
        description="Conchas de vainilla y chocolate salidas del horno hace menos de una hora.",
        category="Panadería",
        image_url="/demo/pan.svg",
        price=2800,
        original=4000,
        stock=20,
        expires_hours=9,
        fresh_hours=9,
        pickup_note="Te las apartamos en caja para que lleguen enteras.",
        views=117,
    ),
    dict(
        business=SECOND_EMAIL,
        key="tortillas-maiz",
        title="Tortillas de maíz · 1 kg",
        description="Tortillas hechas a mano con maíz blanco de la región.",
        category="Básicos",
        image_url="/demo/comida.svg",
        price=2200,
        original=3000,
        stock=25,
        expires_hours=26,
        fresh_hours=26,
        pickup_note="Recoge en el mostrador de abarrotes.",
        views=73,
    ),
    dict(
        business=SECOND_EMAIL,
        key="cafe-olla",
        title="Café de olla · 1 L",
        description="Café de olla con canela y piloncillo, listo para llevar.",
        category="Bebidas",
        image_url="/demo/comida.svg",
        price=2500,
        original=3500,
        stock=12,
        expires_hours=6,
        fresh_hours=6,
        pickup_note="Pasa antes de las 18:00 para el último termo.",
        views=52,
    ),
]

# Reservation rows for the demo businesses. ``code`` is deterministic so the
# presentation can scan/type the same codes every time a fresh seed runs.
DEMO_RESERVATIONS: list[dict] = [
    # Mango: 3 recogidos, 2 confirmados, 3 pendientes, 1 cancelado
    dict(code="BAA-DEMO01", offer="mango-ataulfo", name="María López", phone="9991234567", qty=2, status="picked_up", pickup_h=-26, created_h=52),
    dict(code="BAA-DEMO02", offer="mango-ataulfo", name="Jorge Pech", phone="9998765432", qty=1, status="picked_up", pickup_h=-8, created_h=30),
    dict(code="BAA-DEMO03", offer="mango-ataulfo", name="Ana Ceballos", phone="9997654321", qty=3, status="picked_up", pickup_h=-4, created_h=24),
    dict(code="BAA-DEMO04", offer="mango-ataulfo", name="Luis Canul", phone="9996543210", qty=2, status="confirmed", pickup_h=4, created_h=20),
    dict(code="BAA-DEMO05", offer="mango-ataulfo", name="Paola Mena", phone="9995432109", qty=1, status="confirmed", pickup_h=6, created_h=18),
    dict(code="BAA-DEMO06", offer="mango-ataulfo", name="Diego Aguilar", phone="9994321098", qty=2, status="pending", pickup_h=3, created_h=2),
    dict(code="BAA-DEMO07", offer="mango-ataulfo", name="Sofía Herrera", phone="9993210987", qty=1, status="pending", pickup_h=5, created_h=1),
    dict(code="BAA-DEMO08", offer="mango-ataulfo", name="Ricardo Dzul", phone="9992109876", qty=1, status="cancelled", pickup_h=-20, created_h=48),
    # Fresas: 2 recogidas, 1 confirmada, 1 pendiente
    dict(code="BAA-DEMO09", offer="fresas-charola", name="Valeria Solís", phone="9991112233", qty=2, status="picked_up", pickup_h=-30, created_h=55),
    dict(code="BAA-DEMO10", offer="fresas-charola", name="Emilio Chan", phone="9992223344", qty=2, status="picked_up", pickup_h=-7, created_h=28),
    dict(code="BAA-DEMO11", offer="fresas-charola", name="Regina Pacheco", phone="9993334455", qty=1, status="confirmed", pickup_h=2, created_h=19),
    dict(code="BAA-DEMO12", offer="fresas-charola", name="Héctor Balam", phone="9994445566", qty=2, status="pending", pickup_h=7, created_h=3),
    # Aguacate: 1 recogido, 1 confirmado, 1 pendiente
    dict(code="BAA-DEMO13", offer="aguacate-hass", name="Natalia Cetina", phone="9995556677", qty=2, status="picked_up", pickup_h=-12, created_h=36),
    dict(code="BAA-DEMO14", offer="aguacate-hass", name="Mauricio Uc", phone="9996667788", qty=2, status="confirmed", pickup_h=8, created_h=22),
    dict(code="BAA-DEMO15", offer="aguacate-hass", name="Fernanda Ríos", phone="9997778899", qty=1, status="pending", pickup_h=9, created_h=4),
    # Plátano: 1 recogido, 2 pendientes
    dict(code="BAA-DEMO16", offer="platano-dominico", name="Carmen Itzá", phone="9998889900", qty=3, status="picked_up", pickup_h=-5, created_h=21),
    dict(code="BAA-DEMO17", offer="platano-dominico", name="Tomás Escalante", phone="9999990011", qty=2, status="pending", pickup_h=2, created_h=1),
    dict(code="BAA-DEMO18", offer="platano-dominico", name="Irene Moguel", phone="9990001122", qty=2, status="pending", pickup_h=6, created_h=2),
    # Naranja agotada: 2 recogidas
    dict(code="BAA-DEMO19", offer="naranja-jugo", name="Armando Lara", phone="9991122334", qty=3, status="picked_up", pickup_h=-40, created_h=70),
    dict(code="BAA-DEMO20", offer="naranja-jugo", name="Gloria Medina", phone="9992233445", qty=2, status="picked_up", pickup_h=-32, created_h=60),
    # Jitomate vencido: cancelada
    dict(code="BAA-DEMO21", offer="jitomate-saladet", name="Bruno Cetina", phone="9993344556", qty=2, status="cancelled", pickup_h=-20, created_h=44),
    # Bowl y coctel
    dict(code="BAA-DEMO22", offer="bowl-frutas", name="Paulina Méndez", phone="9994455667", qty=1, status="picked_up", pickup_h=-6, created_h=20),
    dict(code="BAA-DEMO23", offer="bowl-frutas", name="Raúl Baqueiro", phone="9995566778", qty=2, status="confirmed", pickup_h=3, created_h=5),
    dict(code="BAA-DEMO24", offer="coctel-frutas", name="Itzel Canché", phone="9996677889", qty=1, status="pending", pickup_h=4, created_h=1),
    # Abarrotes
    dict(code="BAA-DEMO25", offer="pan-dulce-tanda", name="Lucía Palma", phone="9997788990", qty=1, status="pending", pickup_h=3, created_h=1),
    dict(code="BAA-DEMO26", offer="pan-dulce-tanda", name="Andrés Koh", phone="9998899001", qty=2, status="confirmed", pickup_h=5, created_h=6),
    dict(code="BAA-DEMO27", offer="pan-dulce-tanda", name="Melissa Aguilar", phone="9999900112", qty=2, status="picked_up", pickup_h=-9, created_h=30),
    dict(code="BAA-DEMO28", offer="leche-entera", name="Silvia Pat", phone="9991011123", qty=1, status="pending", pickup_h=4, created_h=2),
    dict(code="BAA-DEMO29", offer="huevo-doce", name="Rodrigo Espadas", phone="9992122234", qty=2, status="confirmed", pickup_h=6, created_h=8),
    dict(code="BAA-DEMO30", offer="conchas-frescas", name="Karla Poot", phone="9993233345", qty=2, status="picked_up", pickup_h=-3, created_h=14),
    dict(code="BAA-DEMO31", offer="conchas-frescas", name="Mario Cetina", phone="9994344456", qty=1, status="pending", pickup_h=2, created_h=1),
    dict(code="BAA-DEMO32", offer="tortillas-maiz", name="Nelly Balam", phone="9995455567", qty=2, status="picked_up", pickup_h=-5, created_h=18),
    dict(code="BAA-DEMO33", offer="cafe-olla", name="Joel May", phone="9996566678", qty=1, status="pending", pickup_h=1, created_h=1),
]

DEMO_CUSTOMERS = [
    (DEMO_CUSTOMER_EMAIL, "María López", "9991234567"),
    ("jorge.demo@baaux.app", "Jorge Pech", "9998765432"),
    ("ana.demo@baaux.app", "Ana Ceballos", "9997654321"),
    ("paulina.demo@baaux.app", "Paulina Méndez", "9994455667"),
]

DEMO_REWARDS = [
    dict(name="10% en tu próximo apartado", description="Cupón para usar en cualquier oferta activa.", points_cost=80, stock=20),
    dict(name="Producto sorpresa del día", description="Un extra de temporada al recoger tu pedido.", points_cost=150, stock=8),
]


def ensure_platform_defaults(db) -> None:
    """Create the rows the app assumes exist (config, plan, superadmin, branch, subscription)."""
    if not db.get(CommercialConfig, 1):
        db.add(CommercialConfig(id=1))

    if not db.scalar(select(Plan.id).limit(1)):
        db.add(Plan(
            name="Básico",
            description="Plan base de baaUx",
            price_cents=9900,
            interval_months=1,
            branch_limit=1,
            is_active=True,
        ))
    db.flush()

    if not db.scalar(select(SuperAdmin.id).limit(1)):
        email = os.getenv("SUPERADMIN_EMAIL", "superadmin@baaux.app").lower().strip()
        password = os.getenv("SUPERADMIN_PASSWORD", "demo1234")
        db.add(SuperAdmin(
            email=email,
            password_hash=hash_password(password),
            full_name="Superadministrador",
            is_active=True,
        ))
    db.flush()

    plan = db.scalar(select(Plan).where(Plan.is_active.is_(True)).order_by(Plan.id))
    for business in db.scalars(select(Business)).all():
        if not db.scalar(select(Branch.id).where(Branch.business_id == business.id)):
            db.add(Branch(
                business_id=business.id,
                name="Sucursal principal",
                slug=f"{business.slug}-principal",
                is_active=True,
                is_default=True,
            ))
        if not db.scalar(select(Subscription.id).where(Subscription.business_id == business.id)):
            db.add(Subscription(
                business_id=business.id,
                plan_id=plan.id if plan else None,
                status="active",
            ))
    db.commit()


def _demo_businesses(db) -> list[Business]:
    return list(
        db.scalars(
            select(Business)
            .join(User, User.id == Business.owner_id)
            .where(User.email.in_((DEMO_EMAIL, SECOND_EMAIL)))
        ).all()
    )


def _add_offer(db, business: Business, spec: dict, now, rng: random.Random) -> Offer:
    offer = Offer(
        business_id=business.id,
        public_id=spec["key"],
        title=spec["title"],
        description=spec["description"],
        category=spec["category"],
        image_url=spec["image_url"],
        price_cents=spec["price"],
        original_price_cents=spec["original"],
        stock=spec["stock"],
        max_per_customer=spec.get("max_per_customer", 0),
        points_enabled=True,
        pickup_note=spec["pickup_note"],
        expires_at=now + timedelta(hours=spec["expires_hours"]),
        created_at=now - timedelta(days=rng.uniform(1, 6)),
    )
    db.add(offer)
    db.flush()
    for _ in range(spec.get("views", 0)):
        db.add(
            OfferView(
                offer_id=offer.id,
                source=rng.choice(["link", "link", "share", "directory"]),
                created_at=now - timedelta(hours=rng.uniform(0, 7 * 24)),
            )
        )
    return offer


def ensure_demo_offers(db, now, rng: random.Random) -> dict[str, Offer]:
    """Create missing demo offers and keep their images pointing at local assets."""
    businesses = {business.owner.email: business for business in _demo_businesses(db)}
    offers: dict[str, Offer] = {}
    for spec in DEMO_OFFERS:
        business = businesses.get(spec["business"])
        if not business:
            continue
        offer = db.scalar(select(Offer).where(Offer.public_id == spec["key"]))
        if offer:
            offer.image_url = spec["image_url"]
            offer.business_id = business.id
            offers[spec["key"]] = offer
            continue
        offers[spec["key"]] = _add_offer(db, business, spec, now, rng)
    db.flush()
    return offers


def ensure_demo_reservations(db, offers: dict[str, Offer], now) -> None:
    """Seed QR-ready reservations once per database (idempotent by public code)."""
    if not offers:
        return

    for item in DEMO_RESERVATIONS:
        if db.scalar(select(Reservation.id).where(Reservation.public_code == item["code"])):
            continue
        offer = offers.get(item["offer"])
        if not offer:
            continue
        pickup_at = now + timedelta(hours=item["pickup_h"])
        created_at = now - timedelta(hours=item["created_h"])
        status_value = item["status"]
        confirmed_at = None
        picked_up_at = None
        if status_value in {"confirmed", "picked_up"}:
            confirmed_at = created_at + timedelta(hours=1)
        if status_value == "picked_up":
            picked_up_at = pickup_at
        db.add(
            Reservation(
                offer_id=offer.id,
                public_code=item["code"],
                customer_name=item["name"],
                customer_phone=item["phone"],
                quantity=item["qty"],
                pickup_at=pickup_at,
                expires_at=pickup_at + timedelta(hours=DEMO_PICKUP_WINDOW_HOURS),
                status=status_value,
                created_at=created_at,
                confirmed_at=confirmed_at,
                picked_up_at=picked_up_at,
                cancelled_at=created_at + timedelta(hours=2) if status_value == "cancelled" else None,
            )
        )
    db.flush()


def ensure_demo_loyalty(db, businesses: list[Business], now) -> None:
    """Create demo customers, balances, movements and rewards."""
    customers: dict[str, Customer] = {}
    for email, name, phone in DEMO_CUSTOMERS:
        customer = db.scalar(select(Customer).where(Customer.email == email))
        if not customer:
            customer = Customer(
                email=email,
                password_hash=hash_password(DEMO_PASSWORD),
                full_name=name,
                phone=phone,
                city="Mérida",
            )
            db.add(customer)
            db.flush()
        customers[phone] = customer

    for business in businesses:
        if not db.scalar(select(Reward.id).where(Reward.business_id == business.id)):
            for reward in DEMO_REWARDS:
                db.add(Reward(business_id=business.id, **reward))

        accounts: dict[int, LoyaltyAccount] = {}
        picked_up = db.scalars(
            select(Reservation)
            .join(Offer, Offer.id == Reservation.offer_id)
            .where(Offer.business_id == business.id, Reservation.status == "picked_up")
            .order_by(Reservation.picked_up_at)
        ).all()
        for reservation in picked_up:
            customer = customers.get(reservation.customer_phone)
            if not customer:
                email = f"cliente.{reservation.customer_phone}@demo.baaux.app"
                customer = db.scalar(select(Customer).where(Customer.email == email))
                if not customer:
                    customer = Customer(
                        email=email,
                        password_hash=hash_password(DEMO_PASSWORD),
                        full_name=reservation.customer_name,
                        phone=reservation.customer_phone,
                        city="Mérida",
                    )
                    db.add(customer)
                    db.flush()
                customers[reservation.customer_phone] = customer
            reservation.customer_id = customer.id
            account = accounts.get(customer.id)
            if not account:
                account = db.scalar(
                    select(LoyaltyAccount).where(
                        LoyaltyAccount.customer_id == customer.id,
                        LoyaltyAccount.business_id == business.id,
                    )
                )
                if not account:
                    account = LoyaltyAccount(customer_id=customer.id, business_id=business.id, points=0)
                    db.add(account)
                    db.flush()
                accounts[customer.id] = account
            already = db.scalar(
                select(PointsMovement.id).where(
                    PointsMovement.account_id == account.id,
                    PointsMovement.reason == "compra",
                    PointsMovement.reference == reservation.public_code,
                )
            )
            if already:
                continue
            points = 15 + reservation.quantity * 5
            account.points += points
            db.add(
                PointsMovement(
                    account_id=account.id,
                    delta=points,
                    reason="compra",
                    reference=reservation.public_code,
                    created_at=reservation.picked_up_at or now,
                )
            )

        # One redemption movement so the history shows both signs.
        first_account = next(iter(accounts.values()), None)
        if first_account and not db.scalar(
            select(PointsMovement.id).where(
                PointsMovement.account_id == first_account.id,
                PointsMovement.reason == "canje",
            )
        ):
            points = min(first_account.points, DEMO_REWARDS[0]["points_cost"])
            if points > 0:
                first_account.points -= points
                db.add(
                    PointsMovement(
                        account_id=first_account.id,
                        delta=-points,
                        reason="canje",
                        reference=DEMO_REWARDS[0]["name"],
                        created_at=now - timedelta(hours=12),
                    )
                )
    db.flush()


def ensure_demo_extras(db) -> None:
    """Flag demo businesses and guarantee the presentation dataset exists."""
    businesses = _demo_businesses(db)
    if not businesses:
        return
    now = utcnow()
    for business in businesses:
        business.is_demo = True
        business.demo_expires_at = business.demo_expires_at or now + timedelta(days=DEMO_EXPIRES_DAYS)
        business.opens_at = business.opens_at or "08:00"
        business.closes_at = business.closes_at or "20:00"
        business.loyalty_enabled = True
        business.points_per_currency = max(business.points_per_currency, 1)
        business.points_per_purchase = max(business.points_per_purchase, 10)
        if business.owner.email == DEMO_EMAIL and not business.logo_url:
            business.logo_url = "/demo/logo-huerta.svg"
    db.flush()

    rng = random.Random(42)
    offers = ensure_demo_offers(db, now, rng)
    ensure_demo_reservations(db, offers, now)
    ensure_demo_loyalty(db, businesses, now)
    db.commit()
    logger.info("Demo extras ensured (businesses: %s)", ", ".join(b.slug for b in businesses))


def refresh_demo_dates(db) -> None:
    now = utcnow()
    changed = False
    for spec in DEMO_OFFERS:
        if spec.get("fresh_hours") is None:
            continue
        offer = db.scalar(select(Offer).where(Offer.public_id == spec["key"]))
        if offer and offer.expires_at < now:
            offer.expires_at = now + timedelta(hours=spec["fresh_hours"])
            changed = True

    demo_ids = [business.id for business in db.scalars(select(Business).where(Business.is_demo.is_(True)))]
    if demo_ids:
        overdue = db.scalars(
            select(Reservation)
            .join(Offer, Offer.id == Reservation.offer_id)
            .where(
                Offer.business_id.in_(demo_ids),
                Reservation.status.in_(("pending", "confirmed")),
                Reservation.pickup_at < now,
            )
            .order_by(Reservation.id)
        ).all()
        for index, reservation in enumerate(overdue):
            reservation.pickup_at = now + timedelta(hours=2 + (index % 6))
            reservation.expires_at = reservation.pickup_at + timedelta(hours=DEMO_PICKUP_WINDOW_HOURS)
            changed = True

    if changed:
        db.commit()
        logger.info("Demo dates refreshed")


def seed_demo_data() -> None:
    db = SessionLocal()
    try:
        ensure_platform_defaults(db)
        if db.scalar(select(func.count(User.id))):
            ensure_demo_extras(db)
            refresh_demo_dates(db)
            return

        now = utcnow()
        rng = random.Random(42)

        demo_user = User(
            email=DEMO_EMAIL,
            password_hash=hash_password(DEMO_PASSWORD),
            full_name="Yahir Ordoñez",
        )
        db.add(demo_user)
        db.flush()

        huerta = Business(
            owner_id=demo_user.id,
            name="Frutería La Huerta",
            slug="fruteria-la-huerta",
            category="Frutería",
            description=(
                "Frutas y verduras seleccionadas cada mañana en el mercado. "
                "Aparta tu oferta y recoge el mismo día en el mostrador."
            ),
            address="Calle 65 #456, entre 52 y 54",
            colony="Centro",
            city="Mérida",
            state="Yucatán",
            phone="9991234567",
            whatsapp="529991234567",
            logo_url="/demo/logo-huerta.svg",
            opens_at="08:00",
            closes_at="20:00",
            plan="pro",
            is_demo=True,
            demo_expires_at=now + timedelta(days=DEMO_EXPIRES_DAYS),
            loyalty_enabled=True,
            points_per_currency=1,
            points_per_purchase=10,
        )
        db.add(huerta)
        db.flush()

        second_user = User(
            email=SECOND_EMAIL,
            password_hash=hash_password(DEMO_PASSWORD),
            full_name="Chelo Uc",
        )
        db.add(second_user)
        db.flush()

        chelo = Business(
            owner_id=second_user.id,
            name="Abarrotes Doña Chelo",
            slug="abarrotes-dona-chelo",
            category="Abarrotes",
            description="Abarrotes de la esquina con precios de barrio. Pan del día y básicos para tu despensa.",
            address="Calle 41 #210, colonia Santa Lucía",
            colony="Santa Lucía",
            city="Mérida",
            state="Yucatán",
            phone="9995554433",
            whatsapp="529995554433",
            logo_url="/demo/logo-chelo.svg",
            opens_at="07:00",
            closes_at="21:00",
            plan="free",
            is_demo=True,
            demo_expires_at=now + timedelta(days=DEMO_EXPIRES_DAYS),
            loyalty_enabled=True,
            points_per_currency=1,
            points_per_purchase=10,
        )
        db.add(chelo)
        db.flush()
        db.commit()

        ensure_demo_extras(db)
        ensure_platform_defaults(db)
        logger.info("Demo data created (user: %s / %s)", DEMO_EMAIL, DEMO_PASSWORD)
    except Exception:
        db.rollback()
        logger.exception("Could not seed demo data")
        raise
    finally:
        db.close()
