"""team_tracking_attribution

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-28 22:00:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '0002'
down_revision: Union[str, None] = '0001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. teams table
    op.create_table(
        'teams',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('slug', sa.String(), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('github_org', sa.String(), nullable=True),
        sa.Column('github_team_slug', sa.String(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_teams_name'), 'teams', ['name'], unique=True)
    op.create_index(op.f('ix_teams_slug'), 'teams', ['slug'], unique=True)
    op.create_index(op.f('ix_teams_github_org'), 'teams', ['github_org'], unique=False)
    op.create_index(op.f('ix_teams_github_team_slug'), 'teams', ['github_team_slug'], unique=False)

    # 2. team_memberships table
    op.create_table(
        'team_memberships',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('team_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('user_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('github_username', sa.String(), nullable=False),
        sa.Column('github_user_id', sa.String(), nullable=True),
        sa.Column('display_name', sa.String(), nullable=True),
        sa.Column('role', sa.String(), nullable=True),
        sa.Column('source', sa.String(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['team_id'], ['teams.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_team_memberships_team_id'), 'team_memberships', ['team_id'], unique=False)
    op.create_index(op.f('ix_team_memberships_user_id'), 'team_memberships', ['user_id'], unique=False)
    op.create_index(op.f('ix_team_memberships_github_username'), 'team_memberships', ['github_username'], unique=False)

    # 3. team_repository_ownership table
    op.create_table(
        'team_repository_ownership',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('team_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('repository_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('path_pattern', sa.String(), nullable=False),
        sa.Column('ownership_source', sa.String(), nullable=True),
        sa.Column('priority', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['repository_id'], ['repositories.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['team_id'], ['teams.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_team_repository_ownership_team_id'), 'team_repository_ownership', ['team_id'], unique=False)
    op.create_index(op.f('ix_team_repository_ownership_repository_id'), 'team_repository_ownership', ['repository_id'], unique=False)

    # 4. change_events table
    op.create_table(
        'change_events',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('repository_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('event_type', sa.String(), nullable=False),
        sa.Column('delivery_id', sa.String(), nullable=True),
        sa.Column('commit_sha', sa.String(), nullable=True),
        sa.Column('base_sha', sa.String(), nullable=True),
        sa.Column('pull_request_number', sa.Integer(), nullable=True),
        sa.Column('pull_request_title', sa.String(), nullable=True),
        sa.Column('pull_request_description', sa.Text(), nullable=True),
        sa.Column('github_username', sa.String(), nullable=True),
        sa.Column('github_user_id', sa.String(), nullable=True),
        sa.Column('developer_name', sa.String(), nullable=True),
        sa.Column('commit_author_name', sa.String(), nullable=True),
        sa.Column('commit_author_email', sa.String(), nullable=True),
        sa.Column('commit_committer_name', sa.String(), nullable=True),
        sa.Column('commit_committer_email', sa.String(), nullable=True),
        sa.Column('pr_author_username', sa.String(), nullable=True),
        sa.Column('pr_assignees', sa.JSON(), nullable=True),
        sa.Column('pr_reviewers', sa.JSON(), nullable=True),
        sa.Column('github_org', sa.String(), nullable=True),
        sa.Column('repository_name', sa.String(), nullable=False),
        sa.Column('commit_timestamp', sa.DateTime(), nullable=True),
        sa.Column('merge_timestamp', sa.DateTime(), nullable=True),
        sa.Column('summary', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['repository_id'], ['repositories.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_change_events_repository_id'), 'change_events', ['repository_id'], unique=False)
    op.create_index(op.f('ix_change_events_event_type'), 'change_events', ['event_type'], unique=False)
    op.create_index(op.f('ix_change_events_delivery_id'), 'change_events', ['delivery_id'], unique=True)
    op.create_index(op.f('ix_change_events_commit_sha'), 'change_events', ['commit_sha'], unique=False)
    op.create_index(op.f('ix_change_events_pull_request_number'), 'change_events', ['pull_request_number'], unique=False)
    op.create_index(op.f('ix_change_events_github_username'), 'change_events', ['github_username'], unique=False)
    op.create_index(op.f('ix_change_events_repository_name'), 'change_events', ['repository_name'], unique=False)

    # 5. changed_files table
    op.create_table(
        'changed_files',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('change_event_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('file_path', sa.String(), nullable=False),
        sa.Column('previous_file_path', sa.String(), nullable=True),
        sa.Column('change_type', sa.String(), nullable=False),
        sa.Column('is_formatting_only', sa.Boolean(), nullable=True),
        sa.Column('diff_content', sa.Text(), nullable=True),
        sa.Column('lines_added', sa.Integer(), nullable=True),
        sa.Column('lines_deleted', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['change_event_id'], ['change_events.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_changed_files_change_event_id'), 'changed_files', ['change_event_id'], unique=False)
    op.create_index(op.f('ix_changed_files_file_path'), 'changed_files', ['file_path'], unique=False)

    # 6. function_change_records table
    op.create_table(
        'function_change_records',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('changed_file_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('function_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('function_name', sa.String(), nullable=False),
        sa.Column('file_path', sa.String(), nullable=False),
        sa.Column('change_type', sa.String(), nullable=False),
        sa.Column('previous_signature', sa.Text(), nullable=True),
        sa.Column('new_signature', sa.Text(), nullable=True),
        sa.Column('previous_line_start', sa.Integer(), nullable=True),
        sa.Column('previous_line_end', sa.Integer(), nullable=True),
        sa.Column('new_line_start', sa.Integer(), nullable=True),
        sa.Column('new_line_end', sa.Integer(), nullable=True),
        sa.Column('changed_parameters', sa.JSON(), nullable=True),
        sa.Column('is_formatting_only', sa.Boolean(), nullable=True),
        sa.Column('diff_snippet', sa.Text(), nullable=True),
        sa.Column('change_summary', sa.Text(), nullable=True),
        sa.Column('commit_sha', sa.String(), nullable=True),
        sa.Column('pull_request_number', sa.Integer(), nullable=True),
        sa.Column('documentation_became_stale', sa.Boolean(), nullable=True),
        sa.Column('documentation_regenerated', sa.Boolean(), nullable=True),
        sa.Column('previous_doc_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('new_doc_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('previous_confidence', sa.String(), nullable=True),
        sa.Column('new_confidence', sa.String(), nullable=True),
        sa.Column('critic_result', sa.JSON(), nullable=True),
        sa.Column('approval_status', sa.String(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['changed_file_id'], ['changed_files.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['function_id'], ['functions.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['new_doc_id'], ['generated_docs.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['previous_doc_id'], ['generated_docs.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_function_change_records_changed_file_id'), 'function_change_records', ['changed_file_id'], unique=False)
    op.create_index(op.f('ix_function_change_records_function_id'), 'function_change_records', ['function_id'], unique=False)
    op.create_index(op.f('ix_function_change_records_function_name'), 'function_change_records', ['function_name'], unique=False)
    op.create_index(op.f('ix_function_change_records_file_path'), 'function_change_records', ['file_path'], unique=False)
    op.create_index(op.f('ix_function_change_records_commit_sha'), 'function_change_records', ['commit_sha'], unique=False)
    op.create_index(op.f('ix_function_change_records_pull_request_number'), 'function_change_records', ['pull_request_number'], unique=False)

    # 7. change_attributions table
    op.create_table(
        'change_attributions',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('change_event_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('changed_file_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('function_change_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('primary_team_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('team_name', sa.String(), nullable=False),
        sa.Column('additional_team_ids', sa.JSON(), nullable=True),
        sa.Column('additional_team_names', sa.JSON(), nullable=True),
        sa.Column('developer_username', sa.String(), nullable=True),
        sa.Column('developer_name', sa.String(), nullable=True),
        sa.Column('committer_username', sa.String(), nullable=True),
        sa.Column('reviewer_usernames', sa.JSON(), nullable=True),
        sa.Column('ownership_source', sa.String(), nullable=False),
        sa.Column('attribution_confidence', sa.String(), nullable=True),
        sa.Column('is_manual_override', sa.Boolean(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['change_event_id'], ['change_events.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['changed_file_id'], ['changed_files.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['function_change_id'], ['function_change_records.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['primary_team_id'], ['teams.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_change_attributions_change_event_id'), 'change_attributions', ['change_event_id'], unique=False)
    op.create_index(op.f('ix_change_attributions_changed_file_id'), 'change_attributions', ['changed_file_id'], unique=False)
    op.create_index(op.f('ix_change_attributions_function_change_id'), 'change_attributions', ['function_change_id'], unique=False)
    op.create_index(op.f('ix_change_attributions_primary_team_id'), 'change_attributions', ['primary_team_id'], unique=False)
    op.create_index(op.f('ix_change_attributions_developer_username'), 'change_attributions', ['developer_username'], unique=False)

    # 8. pull_request_reviews table
    op.create_table(
        'pull_request_reviews',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('change_event_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('reviewer_username', sa.String(), nullable=False),
        sa.Column('reviewer_name', sa.String(), nullable=True),
        sa.Column('review_state', sa.String(), nullable=False),
        sa.Column('review_body', sa.Text(), nullable=True),
        sa.Column('submitted_at', sa.DateTime(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['change_event_id'], ['change_events.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_pull_request_reviews_change_event_id'), 'pull_request_reviews', ['change_event_id'], unique=False)
    op.create_index(op.f('ix_pull_request_reviews_reviewer_username'), 'pull_request_reviews', ['reviewer_username'], unique=False)

    # 9. team_attribution_audit table
    op.create_table(
        'team_attribution_audit',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('attribution_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('previous_team_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('previous_team_name', sa.String(), nullable=True),
        sa.Column('new_team_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('new_team_name', sa.String(), nullable=False),
        sa.Column('changed_by_user_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('reason', sa.Text(), nullable=False),
        sa.Column('timestamp', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['attribution_id'], ['change_attributions.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['changed_by_user_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_team_attribution_audit_attribution_id'), 'team_attribution_audit', ['attribution_id'], unique=False)


def downgrade() -> None:
    op.drop_table('team_attribution_audit')
    op.drop_table('pull_request_reviews')
    op.drop_table('change_attributions')
    op.drop_table('function_change_records')
    op.drop_table('changed_files')
    op.drop_table('change_events')
    op.drop_table('team_repository_ownership')
    op.drop_table('team_memberships')
    op.drop_table('teams')
