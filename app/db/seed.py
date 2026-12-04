"""Idempotent demo dataset so the product can be reviewed end to end."""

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
    Offer,
    OfferView,
    Plan,
    Reservation,
    Subscription,
    SuperAdmin,
    User,
)
from app.utils.text import reservation_code

logger = logging.getLogger("baaux.seed")

DEMO_EMAIL = "demo@baaux.app"
DEMO_PASSWORD = "demo1234"
SECOND_EMAIL = "chelo@baaux.app"

# Demo freshness: on every start, expired demo offers/reservations are moved
# forward so the catalog is never empty. Existing rows are updated, never duplicated.
DEMO_FRESHNESS_HOURS = {
    "mango-ataulfo": 36,
    "fresas-charola": 30,
    "aguacate-hass": 48,
    "platano-dominico": 20,
    "naranja-jugo": 40,
    "pan-dulce-tanda": 12,
    "leche-entera": 16,
    "huevo-doce": 24,
}
DEMO_PICKUP_HOURS = {
    "BAA-CAGB6X04": 4,
    "BAA-KHBWA905": 6,
    "BAA-XYVULD11": 2,
    "BAA-FDQAML14": 5,
    "BAA-FQHXK823": 8,
    "BAA-9KTJ6822": 7,
    "BAA-33595B24": 3,
}
# jitomate-saladet is intentionally kept expired to demonstrate the "Vencidas" filter.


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


def refresh_demo_dates(db) -> None:
    now = utcnow()
    changed = False
    for public_id, hours in DEMO_FRESHNESS_HOURS.items():
        offer = db.scalar(select(Offer).where(Offer.public_id == public_id))
        if offer and offer.expires_at < now:
            offer.expires_at = now + timedelta(hours=hours)
            changed = True
    for code, hours in DEMO_PICKUP_HOURS.items():
        reservation = db.scalar(select(Reservation).where(Reservation.public_code == code))
        if reservation and reservation.status in ("pending", "confirmed") and reservation.pickup_at < now:
            reservation.pickup_at = now + timedelta(hours=hours)
            reservation.expires_at = reservation.pickup_at + timedelta(hours=2)
            changed = True
    if changed:
        db.commit()
        logger.info("Demo dates refreshed")


def seed_demo_data() -> None:
    db = SessionLocal()
    try:
        ensure_platform_defaults(db)
        if db.scalar(select(func.count(User.id))):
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
            plan="pro",
        )
        db.add(huerta)
        db.flush()

        offers: dict[str, Offer] = {}

        def add_offer(
            business: Business,
            key: str,
            *,
            title: str,
            description: str,
            category: str,
            image_url: str | None,
            price: int,
            original: int,
            stock: int,
            expires_hours: float,
            pickup_note: str,
            views: int,
        ) -> Offer:
            offer = Offer(
                business_id=business.id,
                public_id=key,
                title=title,
                description=description,
                category=category,
                image_url=image_url,
                price_cents=price,
                original_price_cents=original,
                stock=stock,
                pickup_note=pickup_note,
                expires_at=now + timedelta(hours=expires_hours),
                created_at=now - timedelta(days=rng.uniform(1, 6)),
            )
            db.add(offer)
            db.flush()
            offers[key] = offer
            for _ in range(views):
                db.add(
                    OfferView(
                        offer_id=offer.id,
                        source=rng.choice(["link", "link", "share", "directory"]),
                        created_at=now - timedelta(hours=rng.uniform(0, 9 * 24)),
                    )
                )
            return offer

        add_offer(
            huerta,
            "mango-ataulfo",
            title="Mango Ataulfo de temporada · 2 kg",
            description=(
                "Caja de 2 kg de mango ataulado, dulce y en su punto exacto. "
                "Ideal para agua fresca, postres o para comer al momento."
            ),
            category="Frutas",
            image_url="/demo/mango.svg",
            price=4500,
            original=7000,
            stock=24,
            expires_hours=30,
            pickup_note="Recoge hoy de 9:00 a 19:00 en el mostrador principal.",
            views=132,
        )
        add_offer(
            huerta,
            "fresas-charola",
            title="Fresas frescas · charola de 500 g",
            description="Fresas seleccionadas del día, dulces y firmes. Últimas charolas de la cosecha.",
            category="Frutas",
            image_url="/demo/fresas.svg",
            price=3500,
            original=6000,
            stock=18,
            expires_hours=26,
            pickup_note="Pasa por ellas antes de las 18:00.",
            views=91,
        )
        add_offer(
            huerta,
            "aguacate-hass",
            title="Aguacate Hass · 1 kg",
            description="Aguacate Hass en su punto, listo para guacamole. Lote limitado del mercado.",
            category="Frutas",
            image_url="/demo/aguacate.svg",
            price=4800,
            original=7500,
            stock=10,
            expires_hours=48,
            pickup_note="Te lo separamos en caja lista para llevar.",
            views=76,
        )
        add_offer(
            huerta,
            "platano-dominico",
            title="Plátano dominico · mano de 5 piezas",
            description="Plátano maduro para licuados y postres. Precio de liquidación por cierre de caja.",
            category="Frutas",
            image_url="/demo/platano.svg",
            price=1500,
            original=2500,
            stock=30,
            expires_hours=20,
            pickup_note="Disponible hasta agotar existencia.",
            views=48,
        )
        add_offer(
            huerta,
            "naranja-jugo",
            title="Naranja de jugo · 3 kg",
            description="Naranja dulce para jugo recién exprimido. Esta oferta ya se agotó.",
            category="Frutas",
            image_url="/demo/naranja.svg",
            price=3000,
            original=4500,
            stock=0,
            expires_hours=40,
            pickup_note="Recoge en el mostrador.",
            views=63,
        )
        add_offer(
            huerta,
            "jitomate-saladet",
            title="Jitomate saladet · 1 kg",
            description="Jitomate de campo para salsa. Oferta de la semana pasada.",
            category="Verduras",
            image_url="/demo/jitomate.svg",
            price=1800,
            original=3000,
            stock=15,
            expires_hours=-24,
            pickup_note="Recoge en tienda.",
            views=39,
        )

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
            plan="free",
        )
        db.add(chelo)
        db.flush()

        add_offer(
            chelo,
            "pan-dulce-tanda",
            title="Pan dulce del día · charola surtida",
            description="Charola con 8 piezas surtidas: conchas, cuernitos y polvorones horneados esta mañana.",
            category="Panadería",
            image_url="/demo/pan.svg",
            price=3500,
            original=5000,
            stock=12,
            expires_hours=12,
            pickup_note="Recoge antes de las 20:00.",
            views=44,
        )
        add_offer(
            chelo,
            "leche-entera",
            title="Leche entera 1 L · 2 piezas",
            description="Paquete de dos litros de leche entera con fecha próxima. Bien fría y en buen estado.",
            category="Lácteos",
            image_url=None,
            price=3600,
            original=5200,
            stock=10,
            expires_hours=36,
            pickup_note="Pasa por la caja con tu código.",
            views=29,
        )
        add_offer(
            chelo,
            "huevo-doce",
            title="Huevo blanco · 12 piezas",
            description="Docena de huevo blanco de granja local. Lote con empaque ligeramente dañado.",
            category="Básicos",
            image_url=None,
            price=3200,
            original=4200,
            stock=8,
            expires_hours=50,
            pickup_note="Recoge en mostrador.",
            views=18,
        )

        reservations: list[dict] = [
            # Mango: 3 recogidos, 2 confirmados, 3 pendientes, 1 cancelado
            dict(offer="mango-ataulfo", name="María López", phone="9991234567", qty=2, status="picked_up", pickup_h=-26, created_h=52),
            dict(offer="mango-ataulfo", name="Jorge Pech", phone="9998765432", qty=1, status="picked_up", pickup_h=-8, created_h=30),
            dict(offer="mango-ataulfo", name="Ana Ceballos", phone="9997654321", qty=4, status="picked_up", pickup_h=-4, created_h=24),
            dict(offer="mango-ataulfo", name="Luis Canul", phone="9996543210", qty=2, status="confirmed", pickup_h=4, created_h=20),
            dict(offer="mango-ataulfo", name="Paola Mena", phone="9995432109", qty=1, status="confirmed", pickup_h=6, created_h=18),
            dict(offer="mango-ataulfo", name="Diego Aguilar", phone="9994321098", qty=2, status="pending", pickup_h=3, created_h=2),
            dict(offer="mango-ataulfo", name="Sofía Herrera", phone="9993210987", qty=1, status="pending", pickup_h=5, created_h=1),
            dict(offer="mango-ataulfo", name="Ricardo Dzul", phone="9992109876", qty=1, status="cancelled", pickup_h=-20, created_h=48),
            # Fresas: 4 recogidas, 1 confirmada, 1 pendiente
            dict(offer="fresas-charola", name="Valeria Solís", phone="9991112233", qty=2, status="picked_up", pickup_h=-30, created_h=55),
            dict(offer="fresas-charola", name="Emilio Chan", phone="9992223344", qty=2, status="picked_up", pickup_h=-7, created_h=28),
            dict(offer="fresas-charola", name="Regina Pacheco", phone="9993334455", qty=1, status="confirmed", pickup_h=2, created_h=19),
            dict(offer="fresas-charola", name="Héctor Balam", phone="9994445566", qty=2, status="pending", pickup_h=7, created_h=3),
            # Aguacate: 2 recogidos, 2 confirmados, 1 pendiente
            dict(offer="aguacate-hass", name="Natalia Cetina", phone="9995556677", qty=2, status="picked_up", pickup_h=-12, created_h=36),
            dict(offer="aguacate-hass", name="Mauricio Uc", phone="9996667788", qty=2, status="confirmed", pickup_h=8, created_h=22),
            dict(offer="aguacate-hass", name="Fernanda Ríos", phone="9997778899", qty=1, status="pending", pickup_h=9, created_h=4),
            # Plátano: 3 recogidos, 2 pendientes
            dict(offer="platano-dominico", name="Carmen Itzá", phone="9998889900", qty=3, status="picked_up", pickup_h=-5, created_h=21),
            dict(offer="platano-dominico", name="Tomás Escalante", phone="9999990011", qty=2, status="pending", pickup_h=2, created_h=1),
            dict(offer="platano-dominico", name="Irene Moguel", phone="9990001122", qty=2, status="pending", pickup_h=6, created_h=2),
            # Naranja agotada: 5 recogidas
            dict(offer="naranja-jugo", name="Armando Lara", phone="9991122334", qty=3, status="picked_up", pickup_h=-40, created_h=70),
            dict(offer="naranja-jugo", name="Gloria Medina", phone="9992233445", qty=2, status="picked_up", pickup_h=-32, created_h=60),
            # Jitomate vencido: cancelada
            dict(offer="jitomate-saladet", name="Bruno Cetina", phone="9993344556", qty=2, status="cancelled", pickup_h=-20, created_h=44),
            # Abarrotes
            dict(offer="pan-dulce-tanda", name="Lucía Palma", phone="9994455667", qty=1, status="pending", pickup_h=3, created_h=1),
            dict(offer="pan-dulce-tanda", name="Andrés Koh", phone="9995566778", qty=2, status="confirmed", pickup_h=5, created_h=6),
            dict(offer="leche-entera", name="Silvia Pat", phone="9996677889", qty=1, status="pending", pickup_h=4, created_h=2),
        ]

        for index, item in enumerate(reservations, start=1):
            offer = offers[item["offer"]]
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
                    public_code=f"BAA-{reservation_code()[-6:]}{index:02d}"[:12],
                    customer_name=item["name"],
                    customer_phone=item["phone"],
                    quantity=item["qty"],
                    pickup_at=pickup_at,
                    status=status_value,
                    created_at=created_at,
                    confirmed_at=confirmed_at,
                    picked_up_at=picked_up_at,
                )
            )

        db.commit()
        ensure_platform_defaults(db)
        logger.info("Demo data created (user: %s / %s)", DEMO_EMAIL, DEMO_PASSWORD)
    except Exception:
        db.rollback()
        logger.exception("Could not seed demo data")
        raise
    finally:
        db.close()
