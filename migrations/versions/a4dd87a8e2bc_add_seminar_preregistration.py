"""add seminar pre-registration (events, pre_registrations)

Revision ID: a4dd87a8e2bc
Revises: d0d01416b356
Create Date: 2026-12-03 09:10:00.000000

"""
from alembic import op
import sqlalchemy as sa

from models import EncryptedString


# revision identifiers, used by Alembic.
revision = 'a4dd87a8e2bc'
down_revision = 'd0d01416b356'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'events',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('plant_id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=200), nullable=False),
        sa.Column('event_date', sa.Date(), nullable=False),
        sa.Column('host', sa.String(length=120), nullable=True),
        sa.Column('token', sa.String(length=64), nullable=False),
        sa.Column('active', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['plant_id'], ['plants.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('events', schema=None) as batch_op:
        batch_op.create_unique_constraint('uq_events_token', ['token'])

    op.create_table(
        'pre_registrations',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('event_id', sa.Integer(), nullable=False),
        sa.Column('visitor_name', EncryptedString(), nullable=False),
        sa.Column('company', sa.String(length=120), nullable=True),
        sa.Column('phone_number', EncryptedString(), nullable=True),
        sa.Column('token', sa.String(length=64), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('visit_id', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['event_id'], ['events.id']),
        sa.ForeignKeyConstraint(['visit_id'], ['visits.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('pre_registrations', schema=None) as batch_op:
        batch_op.create_unique_constraint('uq_pre_registrations_token', ['token'])


def downgrade():
    op.drop_table('pre_registrations')
    with op.batch_alter_table('events', schema=None) as batch_op:
        batch_op.drop_constraint('uq_events_token', type_='unique')
    op.drop_table('events')
