"""Entity resolution. Customers are matched on code, then exact normalised name or alias. Similar names are NEVER merged
automatically: a new customer is created and a possible-duplicate issue is raised for human confirmation."""
from difflib import SequenceMatcher

from sqlalchemy.orm import Session

from ..models import Customer, CustomerAlias, Product, Region, Salesperson
from .common import IssueSpec, mk, norm_key


def similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    r = SequenceMatcher(None, a, b).ratio()
    ta, tb = set(a.split()), set(b.split())
    jac = len(ta & tb) / len(ta | tb) if ta | tb else 0
    return max(r, jac)


class Resolver:
    def __init__(self, db: Session, cfg: dict, file_id: int, dataset: str):
        self.db, self.cfg, self.file_id, self.dataset = db, cfg, file_id, dataset
        self.issues: list[tuple[IssueSpec, int | None]] = []
        self.customers = {c.name_key: c for c in db.query(Customer).all()}
        self.codes = {c.code: c for c in self.customers.values() if c.code}
        self.aliases = {a.alias_key: a.customer_id for a in db.query(CustomerAlias).all()}
        self.by_id = {c.id: c for c in self.customers.values()}
        self.sales = {s.name_key: s for s in db.query(Salesperson).all()}
        self.regions = {r.name_key: r for r in db.query(Region).all()}
        self.products = {p.name: p for p in db.query(Product).all()}

    def note(self, spec: IssueSpec, sheet=None, row_no=None):
        spec.sheet, spec.row_no = sheet, row_no
        self.issues.append((spec, None))

    def salesperson(self, name, sheet=None, row_no=None):
        if not name:
            return None
        k = norm_key(name)
        sp = self.sales.get(k)
        if not sp:
            sp = Salesperson(name=name, name_key=k, is_channel=name in self.cfg.get("channel_salespeople", []))
            self.db.add(sp)
            self.db.flush()
            self.sales[k] = sp
            self.note(mk("new_entity_created", f"New salesperson '{name}' created.", observed=name, sheet=sheet, row_no=row_no))
        return sp

    def region(self, name, sheet=None, row_no=None):
        if not name:
            return None
        k = norm_key(name)
        r = self.regions.get(k)
        if not r:
            r = Region(name=name, name_key=k)
            self.db.add(r)
            self.db.flush()
            self.regions[k] = r
            self.note(mk("new_entity_created", f"New region '{name}' created.", observed=name, sheet=sheet, row_no=row_no))
        return r

    def product(self, name):
        p = self.products.get(name)
        if not p:
            p = Product(name=name)
            self.db.add(p)
            self.db.flush()
            self.products[name] = p
        return p

    def customer(self, name: str, code: str | None = None, sheet=None, row_no=None) -> Customer:
        key = norm_key(name)
        if code and code in self.codes:
            c = self.codes[code]
            if key != c.name_key and key not in self.aliases:
                self._alias(c, name, key)
            return c
        c = self.customers.get(key)
        if c is None and key in self.aliases:
            c = self.by_id[self.aliases[key]]
        if c is not None:
            if code and not c.code:
                c.code = code
                self.codes[code] = c
            return c
        best, best_c = 0.0, None
        for other in self.customers.values():
            s = similarity(key, other.name_key)
            if s > best:
                best, best_c = s, other
        c = Customer(name=name, name_key=key, code=code)
        self.db.add(c)
        self.db.flush()
        self.customers[key], self.by_id[c.id] = c, c
        if code:
            self.codes[code] = c
        if best_c is not None and best >= float(self.cfg["fuzzy_customer_threshold"]):
            c.needs_review = True
            best_c.needs_review = True
            self.note(mk("possible_duplicate_customer",
                         f"'{name}' resembles existing customer '{best_c.name}' (similarity {best:.2f}). Kept separate until confirmed.",
                         observed=name, expected=f"same as '{best_c.name}'?", sheet=sheet, row_no=row_no))
        return c

    def _alias(self, c: Customer, name: str, key: str):
        self.db.add(CustomerAlias(customer_id=c.id, alias=name, alias_key=key))
        self.aliases[key] = c.id


def merge_customers(db: Session, keep_id: int, drop_id: int) -> None:
    """Human-confirmed merge: re-points all records to `keep`, keeps the dropped name as an alias."""
    from ..models import AgingRow, CreditTerms, Payment, SaleLine
    keep, drop = db.get(Customer, keep_id), db.get(Customer, drop_id)
    if not keep or not drop or keep_id == drop_id:
        raise ValueError("invalid merge")
    for model in (SaleLine, Payment):
        db.query(model).filter(model.customer_id == drop_id).update({"customer_id": keep_id})
    # aging snapshots: one row per customer/date, so never sum two rows into one
    for a in db.query(AgingRow).filter(AgingRow.customer_id == drop_id).all():
        clash = db.query(AgingRow).filter_by(customer_id=keep_id, snapshot_date=a.snapshot_date).first()
        if clash:
            raise ValueError(f"Both customers have an aging row for {a.snapshot_date}; resolve manually before merging.")
        a.customer_id = keep_id
    t_drop = db.query(CreditTerms).filter_by(customer_id=drop_id).first()
    if t_drop:
        if db.query(CreditTerms).filter_by(customer_id=keep_id).first():
            db.delete(t_drop)
        else:
            t_drop.customer_id = keep_id
    db.query(CustomerAlias).filter(CustomerAlias.customer_id == drop_id).update({"customer_id": keep_id})
    db.add(CustomerAlias(customer_id=keep_id, alias=drop.name, alias_key=drop.name_key))
    keep.region_id = keep.region_id or drop.region_id
    keep.salesperson_id = keep.salesperson_id or drop.salesperson_id
    dcode, drop.code = drop.code, None  # release the unique code before re-assigning it
    db.flush()
    keep.code = keep.code or dcode
    keep.needs_review = False
    db.flush()
    db.delete(drop)
