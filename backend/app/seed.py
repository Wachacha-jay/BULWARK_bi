from sqlalchemy.orm import Session

from .config import get_settings
from .models import Product, User
from .security import hash_password
from .services.settings import seed_settings


def seed(db: Session) -> None:
    seed_settings(db)
    for name, desc in (("Economy", "Internal skimming coat"), ("Premium", "")):
        if not db.query(Product).filter_by(name=name).first():
            db.add(Product(name=name, description=desc))
    s = get_settings()
    if s.bootstrap_admin_password and not db.query(User).filter_by(email=s.bootstrap_admin_email).first():
        db.add(User(email=s.bootstrap_admin_email, full_name="Administrator", role="Administrator",
                    password_hash=hash_password(s.bootstrap_admin_password)))
    db.commit()
