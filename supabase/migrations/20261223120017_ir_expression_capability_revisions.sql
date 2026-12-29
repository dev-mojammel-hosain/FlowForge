-- B15 · Immutable capability revisions for the typed IR.
--
-- The executable language uses explicit literal, ref, concat, money_2dp and
-- predicate nodes. These revisions express that grammar inside the single
-- flowforge.arg/1 validator; older revisions stay untouched and pinned.

insert into app.capabilities
  (id, app, key, op, version, title, description, profiles, input_schema, output_schema, doc_version, schema_version)
values
  ('bbbbbbbb-0000-4000-8000-000000000113', 'invoice-intake', 'condition.if', 'condition.if@3', 3,
   'Conditional branch', 'Compare a typed value against a confirmed operand and branch on the result.',
   '["desktop","api"]'::jsonb,
   '{"schema_version":"flowforge.arg/1","type":"object","additionalProperties":false,"required":["predicate"],"properties":{"predicate":{"type":"object","additionalProperties":false,"x-predicate":["gt","gte","lt","lte","eq"],"x-operands":{"type":["integer","string"],"x-value-sources":["observed_fact","confirmed_literal","confirmed_answer","literal"]}}}}'::jsonb,
   '{"true":"any","false":"any"}'::jsonb, '2026-12-23', 'flowforge.arg/1'),
  ('bbbbbbbb-0000-4000-8000-000000000114', 'invoice-intake', 'sheets.append', 'sheets.append@3', 3,
   'Append a ledger row', 'Append one typed row to the approved ledger sheet; every value is bound to a producer.',
   '["desktop","api"]'::jsonb,
   '{"schema_version":"flowforge.arg/1","type":"object","additionalProperties":false,"required":["target","row"],"properties":{"target":{"type":"string","minLength":1,"maxLength":200,"x-value-sources":["confirmed_literal","variable_source","literal"]},"fields":{"type":"array","minItems":1,"maxItems":10,"items":{"type":"string","minLength":1,"maxLength":64,"x-value-sources":["observed_fact","confirmed_literal","variable_source","literal"]}},"row":{"type":"object","additionalProperties":false,"required":["supplier_code","invoice_id","issue_date","currency","amount_minor"],"properties":{"supplier_code":{"type":"string","minLength":1,"maxLength":60,"x-value-sources":["observed_fact","confirmed_literal","variable_source","literal"]},"invoice_id":{"type":"string","minLength":1,"maxLength":80,"x-value-sources":["observed_fact","confirmed_literal","variable_source","literal"]},"issue_date":{"type":"string","pattern":"^[0-9]{4}-[0-9]{2}-[0-9]{2}$","x-value-sources":["observed_fact","confirmed_literal","literal"]},"currency":{"type":"string","pattern":"^[A-Z]{3}$","x-value-sources":["observed_fact","confirmed_literal","literal"]},"amount_minor":{"type":"integer","minimum":0,"maximum":1000000000000,"x-money":true,"x-value-sources":["observed_fact","confirmed_literal","literal"]}}}}}'::jsonb,
   '{"row":"object"}'::jsonb, '2026-12-23', 'flowforge.arg/1'),
  ('bbbbbbbb-0000-4000-8000-000000000115', 'invoice-intake', 'slack.post', 'slack.post@3', 3,
   'Notify finance', 'Post a reviewed message built from typed parts to a confirmed destination.',
   '["desktop","api"]'::jsonb,
   '{"schema_version":"flowforge.arg/1","type":"object","additionalProperties":false,"required":["target","text"],"properties":{"target":{"type":"string","minLength":1,"maxLength":200,"x-value-sources":["literal","confirmed_literal"]},"text":{"type":"string","minLength":1,"maxLength":2000,"x-expression":["concat","money_2dp"],"x-value-sources":["confirmed_literal","literal"]}}}'::jsonb,
   '{"message":"string"}'::jsonb, '2026-12-23', 'flowforge.arg/1'),
  ('bbbbbbbb-0000-4000-8000-000000000116', 'invoice-intake', 'invoice.extract', 'invoice.extract@4', 4,
   'Extract invoice fields', 'Extract the versioned invoice record from an approved document reference.',
   '["desktop","api"]'::jsonb,
   '{"schema_version":"flowforge.arg/1","type":"object","additionalProperties":false,"required":["file","schema"],"properties":{"file":{"type":"object","x-value-sources":["observed_fact","variable_source","confirmed_literal"]},"schema":{"type":"string","enum":["usd_invoice/1"]}}}'::jsonb,
   '{"supplier_code":"string","invoice_id":"string","issue_date":"date","currency":"string","amount_minor":"integer"}'::jsonb,
   '2026-12-23', 'flowforge.arg/1')
on conflict (app, op, version) do nothing;

insert into app.capabilities
  (id, app, key, op, version, title, description, profiles, input_schema, output_schema, doc_version, schema_version)
values
  ('bbbbbbbb-0000-4000-8000-000000000117', 'invoice-intake', 'input.document', 'input.document@3', 3,
   'Open the source document', 'The manual trigger supplies the approved document; no argument is required.',
   '["desktop","api"]'::jsonb,
   '{"schema_version":"flowforge.arg/1","type":"object","additionalProperties":false,"properties":{}}'::jsonb,
   '{"file":"object"}'::jsonb, '2026-12-23', 'flowforge.arg/1'),
  ('bbbbbbbb-0000-4000-8000-000000000216', 'lead-qualification', 'input.record', 'input.record@2', 2,
   'Read a typed record', 'Read one typed lead record; the lead id comes from the record itself.',
   '["desktop","api"]'::jsonb,
   '{"schema_version":"flowforge.arg/1","type":"object","additionalProperties":false,"required":["schema"],"properties":{"schema":{"type":"string","enum":["lead/1"]}}}'::jsonb,
   '{"lead_id":"string","email":"string","company":"string","budget_minor":"integer","currency":"string","score":"integer"}'::jsonb,
   '2026-12-23', 'flowforge.arg/1'),
  ('bbbbbbbb-0000-4000-8000-000000000213', 'lead-qualification', 'condition.if', 'condition.if@3', 3,
   'Qualify against a threshold', 'Compare a typed lead value against a confirmed operand and branch.',
   '["desktop","api"]'::jsonb,
   '{"schema_version":"flowforge.arg/1","type":"object","additionalProperties":false,"required":["predicate"],"properties":{"predicate":{"type":"object","additionalProperties":false,"x-predicate":["gt","gte","lt","lte","eq"],"x-operands":{"type":["integer","string"],"x-value-sources":["observed_fact","confirmed_literal","confirmed_answer","literal"]}}}}'::jsonb,
   '{"true":"any","false":"any"}'::jsonb, '2026-12-23', 'flowforge.arg/1'),
  ('bbbbbbbb-0000-4000-8000-000000000214', 'lead-qualification', 'sheets.append', 'sheets.append@3', 3,
   'Append a lead row', 'Append one typed lead row whose values are bound to the record.',
   '["desktop","api"]'::jsonb,
   '{"schema_version":"flowforge.arg/1","type":"object","additionalProperties":false,"required":["target","fields","row"],"properties":{"target":{"type":"string","minLength":1,"maxLength":200,"x-value-sources":["confirmed_literal","variable_source","literal"]},"fields":{"type":"array","minItems":1,"maxItems":10,"items":{"type":"string","minLength":1,"maxLength":64,"x-value-sources":["observed_fact","confirmed_literal","variable_source","literal"]}},"row":{"type":"object","additionalProperties":false,"required":["email","company","budget_minor","currency"],"properties":{"email":{"type":"string","minLength":3,"maxLength":254,"pattern":"^[^@\\s]+@[^@\\s]+$","x-value-sources":["observed_fact","confirmed_literal","literal"]},"company":{"type":"string","minLength":1,"maxLength":120,"x-value-sources":["observed_fact","confirmed_literal","literal"]},"budget_minor":{"type":"integer","minimum":0,"maximum":1000000000000,"x-money":true,"x-value-sources":["observed_fact","confirmed_literal","literal"]},"currency":{"type":"string","pattern":"^[A-Z]{3}$","x-value-sources":["observed_fact","confirmed_literal","literal"]}}}}}'::jsonb,
   '{"row":"object"}'::jsonb, '2026-12-23', 'flowforge.arg/1'),
  ('bbbbbbbb-0000-4000-8000-000000000215', 'lead-qualification', 'slack.post', 'slack.post@3', 3,
   'Notify sales', 'Post a reviewed message built from typed parts to a confirmed destination.',
   '["desktop","api"]'::jsonb,
   '{"schema_version":"flowforge.arg/1","type":"object","additionalProperties":false,"required":["target","text"],"properties":{"target":{"type":"string","minLength":1,"maxLength":200,"x-value-sources":["literal","confirmed_literal"]},"text":{"type":"string","minLength":1,"maxLength":2000,"x-expression":["concat","money_2dp"],"x-value-sources":["confirmed_literal","literal"]}}}'::jsonb,
   '{"message":"string"}'::jsonb, '2026-12-23', 'flowforge.arg/1')
on conflict (app, op, version) do nothing;

-- Immutable approved projections. A projection is append-only per flow and draft
-- revision; no update or delete path exists for the API role.
create table if not exists app.flow_projections (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null,
  flow_id uuid not null,
  draft_revision integer not null check (draft_revision > 0),
  ir_schema text not null check (ir_schema = 'flowforge.ir/1'),
  workflow_identity text not null check (workflow_identity ~ '^[a-f0-9]{64}$'),
  decision_identity text not null check (decision_identity ~ '^[a-f0-9]{64}$'),
  projection jsonb not null check (jsonb_typeof(projection) = 'object'),
  approved_by uuid not null references auth.users (id) on delete cascade,
  created_at timestamptz not null default now(),
  unique (flow_id, draft_revision),
  foreign key (flow_id, workspace_id) references app.flows (id, workspace_id) on delete cascade
);

alter table app.flow_projections enable row level security;
alter table app.flow_projections force row level security;

drop policy if exists projections_api_select on app.flow_projections;
create policy projections_api_select on app.flow_projections for select to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists projections_api_insert on app.flow_projections;
create policy projections_api_insert on app.flow_projections for insert to flowforge_api
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));

grant select, insert on app.flow_projections to flowforge_api;
revoke all on app.flow_projections from anon;
revoke all on app.flow_projections from authenticated;

insert into app.catalog_chunks (id, capability_id, chunk_index, lexical_document)
values
  ('bbbbbbbb-0000-4000-8000-000000000501', 'bbbbbbbb-0000-4000-8000-000000000113', 0,
   'A typed condition compares two operands with gt, gte, lt, lte or eq and names both branch ports. A threshold is a confirmed operand, never one observed example.'),
  ('bbbbbbbb-0000-4000-8000-000000000502', 'bbbbbbbb-0000-4000-8000-000000000114', 0,
   'The typed ledger append binds each row value to a producer field and names the confirmed sheet destination. Unknown row keys and unbound values are refused.'),
  ('bbbbbbbb-0000-4000-8000-000000000503', 'bbbbbbbb-0000-4000-8000-000000000115', 0,
   'A reviewed finance message is built from typed parts and posted to a confirmed destination; a model cannot invent the recipient.'),
  ('bbbbbbbb-0000-4000-8000-000000000504', 'bbbbbbbb-0000-4000-8000-000000000116', 0,
   'Invoice extraction reads the versioned usd_invoice/1 record from an approved document reference.'),
  ('bbbbbbbb-0000-4000-8000-000000000505', 'bbbbbbbb-0000-4000-8000-000000000216', 0,
   'A typed lead record supplies lead id, email, company, budget in minor units, currency and score.'),
  ('bbbbbbbb-0000-4000-8000-000000000506', 'bbbbbbbb-0000-4000-8000-000000000213', 0,
   'A typed lead condition compares the score or budget with a confirmed operand and names both branches.'),
  ('bbbbbbbb-0000-4000-8000-000000000507', 'bbbbbbbb-0000-4000-8000-000000000214', 0,
   'The lead ledger append binds email, company, budget and currency to the typed record and a confirmed destination.'),
  ('bbbbbbbb-0000-4000-8000-000000000508', 'bbbbbbbb-0000-4000-8000-000000000215', 0,
   'A reviewed sales message is built from typed lead parts and posted to a confirmed destination.'),
  ('bbbbbbbb-0000-4000-8000-000000000509', 'bbbbbbbb-0000-4000-8000-000000000117', 0,
   'The manual trigger opens the approved source document and supplies its file reference; no argument is needed.')
on conflict (id) do nothing;


