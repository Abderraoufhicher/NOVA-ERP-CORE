"""Compatibility revision: void audit fields are created with the base credit-note schema.

This revision is intentionally a no-op because arcn20261210a already creates
voided_by, voided_at and void_reason. Keeping the revision preserves the
existing migration chain without attempting to add the same columns twice.
"""
revision = "arcn20261210b"
down_revision = "arct20261210a"
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    pass
