"""add photo thumbnail filename

Revision ID: d0d01416b356
Revises: 159f00186d0b
Create Date: 2026-12-03 09:05:00.000000

"""
from alembic import op
import sqlalchemy as sa

from models import EncryptedString


# revision identifiers, used by Alembic.
revision = 'd0d01416b356'
down_revision = '159f00186d0b'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('visits', schema=None) as batch_op:
        batch_op.add_column(sa.Column('photo_thumb_filename', sa.String(length=255), nullable=True))


def downgrade():
    with op.batch_alter_table('visits', schema=None) as batch_op:
        batch_op.drop_column('photo_thumb_filename')
