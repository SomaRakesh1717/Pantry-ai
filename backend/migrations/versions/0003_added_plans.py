"""Track meal plans added to shopping lists."""
from alembic import op
from backend.production import AddedPlan

revision = "0003_added_plans"
down_revision = "0002_saved_recipes"
branch_labels = None
depends_on = None


def upgrade():
    AddedPlan.__table__.create(op.get_bind(), checkfirst=True)


def downgrade():
    AddedPlan.__table__.drop(op.get_bind(), checkfirst=True)
