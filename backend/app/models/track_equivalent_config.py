"""Temporal conversion rules. Revisions are append-only; no operational deletes."""
from app.extensions import db


class TrackEquivalentStateORM(db.Model):
    __tablename__ = "track_equivalent_state"
    id = db.Column(db.Integer, primary_key=True)
    version = db.Column(db.Integer, nullable=False)
    __table_args__ = (db.CheckConstraint("id = 1 AND version >= 1", name="ck_eq_state"),)


class TrackEquivalentAuditORM(db.Model):
    __tablename__ = "track_equivalent_audit"
    version = db.Column(db.Integer, primary_key=True)
    actor_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="RESTRICT"))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False)
    operation = db.Column(db.String(32), nullable=False)
    reason = db.Column(db.Text, nullable=False)
    before_json = db.Column(db.JSON, nullable=False)
    after_json = db.Column(db.JSON, nullable=False)


class TrackEquivalentCategoryORM(db.Model):
    __tablename__ = "track_equivalent_categories"
    id = db.Column(db.Integer, primary_key=True)
    provider = db.Column(db.String(16), nullable=False)
    key = db.Column(db.String(64), nullable=False)
    name = db.Column(db.String(120), nullable=False)
    active = db.Column(db.Boolean, nullable=False)
    estimated = db.Column(db.Boolean, nullable=False, default=False)
    __table_args__ = (
        db.UniqueConstraint("provider", "key", name="uq_eq_category_key"),
        db.UniqueConstraint("id", "provider", name="uq_eq_category_provider"),
        db.CheckConstraint("provider IN ('wellhub', 'totalpass')", name="ck_eq_provider"),
    )


class TrackEquivalentFactorORM(db.Model):
    __tablename__ = "track_equivalent_factors"
    category_id = db.Column(db.Integer, db.ForeignKey("track_equivalent_categories.id", ondelete="RESTRICT"), primary_key=True)
    effective_from = db.Column(db.Date, primary_key=True)
    version = db.Column(db.Integer, db.ForeignKey("track_equivalent_audit.version", ondelete="RESTRICT"), primary_key=True)
    divisor = db.Column(db.Numeric(12, 4), nullable=False)
    __table_args__ = (
        db.CheckConstraint("divisor > 0 AND divisor <= 99999999.9999", name="ck_eq_divisor"),
    )


class TrackEquivalentAssignmentORM(db.Model):
    __tablename__ = "track_equivalent_assignments"
    branch = db.Column(db.Text, db.ForeignKey("track_branch_catalog.sucursal_canon", ondelete="RESTRICT"), primary_key=True)
    provider = db.Column(db.String(16), primary_key=True)
    effective_from = db.Column(db.Date, primary_key=True)
    version = db.Column(db.Integer, db.ForeignKey("track_equivalent_audit.version", ondelete="RESTRICT"), primary_key=True)
    category_id = db.Column(db.Integer, nullable=False)
    __table_args__ = (
        db.ForeignKeyConstraint(["category_id", "provider"], ["track_equivalent_categories.id", "track_equivalent_categories.provider"], ondelete="RESTRICT"),
    )


class TrackEquivalentOperatingMonthORM(db.Model):
    """Month-resolution evidence for legacy clubs without an Opening record."""
    __tablename__ = "track_equivalent_operating_months"
    branch = db.Column(db.Text, db.ForeignKey("track_branch_catalog.sucursal_canon", ondelete="RESTRICT"), primary_key=True)
    first_operating_month = db.Column(db.Date, nullable=False)
    evidence = db.Column(db.Text, nullable=False)
