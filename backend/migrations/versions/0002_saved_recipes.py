"""Store recipe bookmarks per account."""
from alembic import op
from backend.production import SavedRecipe

revision = "0002_saved_recipes"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade():
    SavedRecipe.__table__.create(op.get_bind(), checkfirst=True)


def downgrade():
    SavedRecipe.__table__.drop(op.get_bind(), checkfirst=True)
