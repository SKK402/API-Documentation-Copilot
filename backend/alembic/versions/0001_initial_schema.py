"""initial_schema

Revision ID: 0001
Revises: 
Create Date: 2026-11-13 16:45:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '0001'
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. users table
    op.create_table(
        'users',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('email', sa.String(), nullable=False),
        sa.Column('hashed_password', sa.String(), nullable=False),
        sa.Column('full_name', sa.String(), nullable=True),
        sa.Column('role', sa.Enum('ENGINEER', 'TECH_LEAD', 'ADMIN', name='userrole'), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_users_email'), 'users', ['email'], unique=True)

    # 2. repositories table
    op.create_table(
        'repositories',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('git_url', sa.String(), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('default_branch', sa.String(), nullable=True),
        sa.Column('owner_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            'status',
            sa.Enum('PENDING', 'CLONING', 'PARSING', 'GENERATING', 'READY', 'FLAGGED', 'ERROR', name='repositorystatus'),
            nullable=False
        ),
        sa.Column('function_count', sa.Integer(), nullable=True),
        sa.Column('doc_coverage_pct', sa.Float(), nullable=True),
        sa.Column('last_scanned_at', sa.DateTime(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['owner_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('git_url')
    )
    op.create_index(op.f('ix_repositories_owner_id'), 'repositories', ['owner_id'], unique=False)
    op.create_index(op.f('ix_repositories_git_url'), 'repositories', ['git_url'], unique=True)

    # 3. functions table
    op.create_table(
        'functions',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('repository_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('file_path', sa.String(), nullable=False),
        sa.Column('class_name', sa.String(), nullable=True),
        sa.Column('signature_hash', sa.String(), nullable=False),
        sa.Column('parameters', sa.JSON(), nullable=True),
        sa.Column('return_type', sa.String(), nullable=True),
        sa.Column('existing_docstring', sa.Text(), nullable=True),
        sa.Column('decorators', sa.JSON(), nullable=True),
        sa.Column('line_start', sa.Integer(), nullable=False),
        sa.Column('line_end', sa.Integer(), nullable=False),
        sa.Column('is_async', sa.Boolean(), nullable=True),
        sa.Column('is_method', sa.Boolean(), nullable=True),
        sa.Column('source_snippet', sa.Text(), nullable=True),
        sa.Column(
            'status',
            sa.Enum('PENDING', 'GENERATING', 'REVIEW', 'APPROVED', 'FLAGGED', 'STALE', 'ERROR', name='functionstatus'),
            nullable=False
        ),
        sa.Column('approved_at', sa.DateTime(), nullable=True),
        sa.Column('approved_by', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['approved_by'], ['users.id']),
        sa.ForeignKeyConstraint(['repository_id'], ['repositories.id']),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_functions_name'), 'functions', ['name'], unique=False)
    op.create_index(op.f('ix_functions_repository_id'), 'functions', ['repository_id'], unique=False)

    # 4. generated_docs table
    op.create_table(
        'generated_docs',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('function_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('content_markdown', sa.Text(), nullable=False),
        sa.Column('raw_json', sa.JSON(), nullable=True),
        sa.Column('model_used', sa.String(), nullable=False),
        sa.Column('token_usage', sa.JSON(), nullable=True),
        sa.Column('llm_cost_usd', sa.Float(), nullable=True),
        sa.Column('status', sa.Enum('DRAFT', 'VERIFIED', 'READY', 'REJECTED', name='docstatus'), nullable=False),
        sa.Column('version', sa.String(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['function_id'], ['functions.id']),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_generated_docs_function_id'), 'generated_docs', ['function_id'], unique=False)

    # 5. critic_findings table
    op.create_table(
        'critic_findings',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('generated_doc_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('unsupported_claims', sa.JSON(), nullable=True),
        sa.Column('confidence', sa.Enum('HIGH', 'MEDIUM', 'LOW', name='confidencelevel'), nullable=False),
        sa.Column('deterministic_checks_passed', sa.Boolean(), nullable=True),
        sa.Column('total_claims', sa.Integer(), nullable=True),
        sa.Column('supported_claims_count', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['generated_doc_id'], ['generated_docs.id']),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_critic_findings_generated_doc_id'), 'critic_findings', ['generated_doc_id'], unique=False)

    # 6. staleness_flags table
    op.create_table(
        'staleness_flags',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('function_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('old_signature_hash', sa.String(), nullable=True),
        sa.Column('new_signature_hash', sa.String(), nullable=False),
        sa.Column('old_signature', sa.Text(), nullable=True),
        sa.Column('new_signature', sa.Text(), nullable=True),
        sa.Column('change_description', sa.Text(), nullable=True),
        sa.Column('is_resolved', sa.Boolean(), nullable=True),
        sa.Column('override_justification', sa.Text(), nullable=True),
        sa.Column('resolved_by', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('detected_at', sa.DateTime(), nullable=True),
        sa.Column('resolved_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['function_id'], ['functions.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['resolved_by'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_staleness_flags_function_id'), 'staleness_flags', ['function_id'], unique=False)
    op.create_index(op.f('ix_staleness_flags_is_resolved'), 'staleness_flags', ['is_resolved'], unique=False)

    # 7. qa_sessions table
    op.create_table(
        'qa_sessions',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('repository_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('user_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('question', sa.Text(), nullable=False),
        sa.Column('answer', sa.Text(), nullable=False),
        sa.Column('retrieval_confidence', sa.String(), nullable=True),
        sa.Column('response_time_ms', sa.Float(), nullable=True),
        sa.Column('model_used', sa.String(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['repository_id'], ['repositories.id']),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_qa_sessions_repository_id'), 'qa_sessions', ['repository_id'], unique=False)

    # 8. citations table
    op.create_table(
        'citations',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('qa_session_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('function_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('file_path', sa.String(), nullable=False),
        sa.Column('line_start', sa.Integer(), nullable=True),
        sa.Column('line_end', sa.Integer(), nullable=True),
        sa.Column('relevance_score', sa.Float(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['function_id'], ['functions.id']),
        sa.ForeignKeyConstraint(['qa_session_id'], ['qa_sessions.id']),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_citations_qa_session_id'), 'citations', ['qa_session_id'], unique=False)


def downgrade() -> None:
    op.drop_table('citations')
    op.drop_table('qa_sessions')
    op.drop_table('staleness_flags')
    op.drop_table('critic_findings')
    op.drop_table('generated_docs')
    op.drop_table('functions')
    op.drop_table('repositories')
    op.drop_table('users')
    op.execute("DROP TYPE IF EXISTS confidencelevel CASCADE;")
    op.execute("DROP TYPE IF EXISTS docstatus CASCADE;")
    op.execute("DROP TYPE IF EXISTS functionstatus CASCADE;")
    op.execute("DROP TYPE IF EXISTS repositorystatus CASCADE;")
    op.execute("DROP TYPE IF EXISTS userrole CASCADE;")
