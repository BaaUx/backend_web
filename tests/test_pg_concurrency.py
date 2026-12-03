import os
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

import pytest

TEST_DB = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not TEST_DB, reason="TEST_DATABASE_URL not set (PostgreSQL required)")

def _setup():
    os.environ["DATABASE_URL"] = TEST_DB
    os.environ["ENVIRONMENT"] = "test"
    os.environ["SECRET_KEY"] = "test-secret-key-with-at-least-32-bytes"
    os.environ["AUTO_CREATE_TABLES"] = "false"
    os.environ["SEED_DEMO"] = "false"
    os.environ["UPLOAD_DIR"] = os.path.abspath("./test_uploads_pg")
    from app.db.base import Base
    from app.db.session import engine, SessionLocal
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    return SessionLocal, engine

def _register(db, email, biz):
    from app.models import User, Business
    from app.core.security import hash_password
    from app.utils.text import slugify
    u = User(email=email, password_hash=hash_password("demo1234"), full_name="Owner", role="owner")
    db.add(u); db.flush()
    b = Business(owner_id=u.id, name=biz, slug=slugify(biz), colony="Centro", city="Merida", state="Yucatan")
    db.add(b); db.commit(); db.refresh(b)
    return b

def _offer(db, biz_id, stock=10):
    from app.models import Offer
    from app.utils.text import short_code
    from zoneinfo import ZoneInfo
    try: tz = ZoneInfo("America/Merida")
    except Exception: tz = timezone(timedelta(hours=-6))
    exp = datetime.now(tz).replace(hour=23, minute=59, second=59, microsecond=0)
    o = Offer(business_id=biz_id, public_id=short_code(8).lower(), title="Oferta PG", description="d", category="Frutas",
              image_url=None, price_cents=1000, original_price_cents=2000, stock=stock, max_per_customer=0,
              payment_mode="in_store", expires_at=exp, status="active")
    db.add(o); db.commit(); db.refresh(o)
    return o

def _customer(db, i):
    from app.models import Customer
    from app.core.security import hash_password
    c = Customer(email=f"c{i}@pg.com", password_hash=hash_password("demo1234"), full_name=f"Cliente {i}", phone=f"999100{i:04d}")
    db.add(c); db.commit(); db.refresh(c)
    return c

def test_pg_50_clients_10_units_no_oversell():
    SessionLocal, engine = _setup()
    db = SessionLocal()
    try:
        biz = _register(db, "owner@pg.com", "Neg PG")
        offer = _offer(db, biz.id, stock=10)
        customers = [_customer(db, i) for i in range(50)]
    finally:
        db.close()

    from app.services.reservations import create_public
    from app.schemas.reservation import ReservationCreate
    from app.core.errors import ConflictError

    results = {"ok": 0, "conflict": 0, "other": 0}
    lock = threading.Lock()

    def attempt(cust_id):
        s = SessionLocal()
        try:
            payload = ReservationCreate(customer_name=f"Cliente {cust_id}", customer_phone=f"999100{cust_id:04d}", quantity=1)
            # reload offer in this session
            from app.models import Offer
            off = s.get(Offer, offer.id)
            create_public(s, off, payload, customer_id=cust_id)
            with lock: results["ok"] += 1
        except ConflictError:
            with lock: results["conflict"] += 1
        except Exception as e:
            with lock: results["other"] += 1
        finally:
            s.close()

    with ThreadPoolExecutor(max_workers=20) as ex:
        futs = [ex.submit(attempt, c.id) for c in customers]
        for f in as_completed(futs):
            f.result()

    assert results["ok"] == 10, results
    assert results["conflict"] == 40, results
    assert results["other"] == 0, results

    db = SessionLocal()
    try:
        from app.models import Reservation, Offer
        off = db.get(Offer, offer.id)
        active = db.query(Reservation).filter(Reservation.offer_id==off.id, Reservation.status.in_(["pending","confirmed"])).count()
        assert active == 10
        assert off.stock == 10
    finally:
        db.close()


def test_pg_concurrent_pickup_idempotent():
    SessionLocal, _ = _setup()
    db = SessionLocal()
    try:
        biz = _register(db, "o2@pg.com", "Neg2")
        offer = _offer(db, biz.id, stock=5)
        cust = _customer(db, 100)
    finally:
        db.close()
    from app.services.reservations import create_public, confirm_pickup
    from app.schemas.reservation import ReservationCreate
    from app.models import Offer, Business
    s = SessionLocal()
    try:
        off = s.get(Offer, offer.id)
        r = create_public(s, off, ReservationCreate(customer_name="C", customer_phone="9991000100", quantity=1), customer_id=cust.id)
        code = r.public_code
    finally:
        s.close()

    results = {"ok":0,"conflict":0,"other":0}
    lock = threading.Lock()
    def do_pick():
        s = SessionLocal()
        try:
            b = s.get(Business, biz.id)
            confirm_pickup(s, b, code)
            with lock: results["ok"] += 1
        except Exception as e:
            from app.core.errors import ConflictError
            if isinstance(e, ConflictError): 
                with lock: results["conflict"] += 1
            else:
                with lock: results["other"] += 1
        finally:
            s.close()
    with ThreadPoolExecutor(max_workers=10) as ex:
        futs=[ex.submit(do_pick) for _ in range(10)]
        for f in as_completed(futs): f.result()
    assert results["ok"] == 1, results
    assert results["other"] == 0, results
