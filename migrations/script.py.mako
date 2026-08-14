"""${message}

Revision ID: ${up_revision}
Revises: ${down_revision | comma,n}
Create Date: ${create_date}

"""
from alembic import op
import sqlalchemy as sa
${imports if imports else ""}

# Alembic's autogenerate doesn't reliably render an import for this
# project's custom EncryptedString column type (used for visitor_name,
# phone_number, vehicle_number) even when a migration references it --
# this happened three separate times before this line was added here
# permanently. Importing it unconditionally is harmless even for
# migrations that don't use it (just an unused import), and guarantees
# `flask db upgrade` won't hit a NameError on a fresh EncryptedString
# migration again. If you add other custom column types to models.py,
# consider adding them here too.
from models import EncryptedString

# revision identifiers, used by Alembic.
revision = ${repr(up_revision)}
down_revision = ${repr(down_revision)}
branch_labels = ${repr(branch_labels)}
depends_on = ${repr(depends_on)}


def upgrade():
    ${upgrades if upgrades else "pass"}


def downgrade():
    ${downgrades if downgrades else "pass"}
