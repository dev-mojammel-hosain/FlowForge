-- R03 · Versioned capability arguments and authenticated provenance.
--
-- Capability cards stay immutable: every eligible operation gets a new revision
-- with a closed, versioned argument schema; older revisions are untouched and stay
-- readable by exact version. Confirmed values are appended to a per-analysis
-- decision log and supersede only by reference, so opposing claims are preserved.
-- Existing drafts that pinned a legacy shallow schema become editable manual drafts.

alter table app.capabilities
  add column if not exists schema_version text not null default 'legacy/0';

alter table app.capabilities
  drop constraint if exists capabilities_schema_version_check;
alter table app.capabilities
  add constraint capabilities_schema_version_check
  check (schema_version in ('legacy/0', 'flowforge.arg/1'));

-- Invoice intake · closed argument schemas (versioned revisions, never edits).
insert into app.capabilities
  (id, app, key, op, version, title, description, profiles, input_schema, output_schema, doc_version, schema_version)
values
  ('bbbbbbbb-0000-4000-8000-000000000107', 'invoice-intake', 'input.document', 'input.document@2', 2,
   'Read a document', 'Open an approved uploaded or connected PDF as the invoice source.',
   '["desktop","api"]'::jsonb,
   '{"schema_version":"flowforge.arg/1","type":"object","additionalProperties":false,"required":["file"],"properties":{"file":{"type":"object","x-reference-only":true,"x-value-sources":["variable_source","secret_handle"]}}}'::jsonb,
   '{"file":"object"}'::jsonb, '2026-12-23', 'flowforge.arg/1'),
  ('bbbbbbbb-0000-4000-8000-000000000108', 'invoice-intake', 'invoice.extract', 'invoice.extract@3', 3,
   'Extract invoice fields', 'Extract supplier code, invoice id, issue date, currency and amount in minor units.',
   '["desktop","api"]'::jsonb,
   '{"schema_version":"flowforge.arg/1","type":"object","additionalProperties":false,"required":["file","schema"],"properties":{"file":{"type":"object","x-reference-only":true,"x-value-sources":["variable_source","secret_handle"]},"schema":{"type":"string","enum":["usd_invoice"]}}}'::jsonb,
   '{"supplier_code":"string","invoice_id":"string","issue_date":"date","currency":"string","amount_minor":"integer"}'::jsonb,
   '2026-12-23', 'flowforge.arg/1'),
  ('bbbbbbbb-0000-4000-8000-000000000109', 'invoice-intake', 'sheets.append', 'sheets.append@2', 2,
   'Append a ledger row', 'Append one typed row to the approved ledger sheet through the local connector stub.',
   '["desktop","api"]'::jsonb,
   '{"schema_version":"flowforge.arg/1","type":"object","additionalProperties":false,"required":["target","row"],"properties":{"target":{"type":"string","minLength":1,"maxLength":200,"x-reference-only":true,"x-value-sources":["confirmed_literal","variable_source"]},"row":{"type":"object","additionalProperties":false,"required":["supplier_code","invoice_id","issue_date","currency","amount_minor"],"properties":{"supplier_code":{"type":"string","minLength":1,"maxLength":60},"invoice_id":{"type":"string","minLength":1,"maxLength":80},"issue_date":{"type":"string","pattern":"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"},"currency":{"type":"string","pattern":"^[A-Z]{3}$"},"amount_minor":{"type":"integer","minimum":0,"maximum":1000000000000,"x-money":true}}}}}'::jsonb,
   '{"row":"object"}'::jsonb, '2026-12-23', 'flowforge.arg/1'),
  ('bbbbbbbb-0000-4000-8000-000000000110', 'invoice-intake', 'condition.if', 'condition.if@2', 2,
   'Conditional branch', 'Compare a typed value against a confirmed literal and branch on the result.',
   '["desktop","api"]'::jsonb,
   '{"schema_version":"flowforge.arg/1","type":"object","additionalProperties":false,"required":["field","operator","value"],"properties":{"field":{"type":"string","minLength":1,"maxLength":60,"x-reference-only":true,"x-value-sources":["confirmed_literal"]},"operator":{"type":"string","enum":["gt","gte","lt","lte","eq"]},"value":{"type":["integer","string"],"x-reference-only":true,"x-value-sources":["confirmed_literal","confirmed_answer"]}}}'::jsonb,
   '{"true":"any","false":"any"}'::jsonb, '2026-12-23', 'flowforge.arg/1'),
  ('bbbbbbbb-0000-4000-8000-000000000111', 'invoice-intake', 'slack.post', 'slack.post@2', 2,
   'Notify finance', 'Post a reviewed message to the approved finance channel.',
   '["desktop","api"]'::jsonb,
   '{"schema_version":"flowforge.arg/1","type":"object","additionalProperties":false,"required":["target","text"],"properties":{"target":{"type":"string","minLength":1,"maxLength":200,"x-reference-only":true,"x-value-sources":["confirmed_literal","variable_source"]},"text":{"type":"string","minLength":1,"maxLength":2000,"x-reference-only":true,"x-value-sources":["confirmed_literal"]}}}'::jsonb,
   '{"message":"string"}'::jsonb, '2026-12-23', 'flowforge.arg/1'),
  ('bbbbbbbb-0000-4000-8000-000000000112', 'invoice-intake', 'finish', 'finish@2', 2,
   'Finish the run', 'End the run without a further effect.',
   '["desktop","api"]'::jsonb,
   '{"schema_version":"flowforge.arg/1","type":"object","additionalProperties":false,"properties":{}}'::jsonb,
   '{}'::jsonb, '2026-12-23', 'flowforge.arg/1')
on conflict (app, op, version) do nothing;

-- Lead qualification · closed argument schemas.
insert into app.capabilities
  (id, app, key, op, version, title, description, profiles, input_schema, output_schema, doc_version, schema_version)
values
  ('bbbbbbbb-0000-4000-8000-000000000207', 'lead-qualification', 'lead.capture', 'lead.capture@2', 2,
   'Capture a lead', 'Read the inbound lead fields from the approved form event.',
   '["desktop","api"]'::jsonb,
   '{"schema_version":"flowforge.arg/1","type":"object","additionalProperties":false,"required":["event"],"properties":{"event":{"type":"object","x-reference-only":true,"x-value-sources":["variable_source","secret_handle"]}}}'::jsonb,
   '{"email":"string","company":"string","budget_minor":"integer","currency":"string"}'::jsonb,
   '2026-12-23', 'flowforge.arg/1'),
  ('bbbbbbbb-0000-4000-8000-000000000208', 'lead-qualification', 'sheets.append', 'sheets.append@2', 2,
   'Append a lead row', 'Append one typed lead row to the approved sheet.',
   '["desktop","api"]'::jsonb,
   '{"schema_version":"flowforge.arg/1","type":"object","additionalProperties":false,"required":["target","row"],"properties":{"target":{"type":"string","minLength":1,"maxLength":200,"x-reference-only":true,"x-value-sources":["confirmed_literal","variable_source"]},"row":{"type":"object","additionalProperties":false,"required":["email","company","budget_minor","currency"],"properties":{"email":{"type":"string","minLength":3,"maxLength":254,"pattern":"^[^@\\s]+@[^@\\s]+$"},"company":{"type":"string","minLength":1,"maxLength":120},"budget_minor":{"type":"integer","minimum":0,"maximum":1000000000000,"x-money":true},"currency":{"type":"string","pattern":"^[A-Z]{3}$"}}}}}'::jsonb,
   '{"row":"object"}'::jsonb, '2026-12-23', 'flowforge.arg/1'),
  ('bbbbbbbb-0000-4000-8000-000000000209', 'lead-qualification', 'condition.if', 'condition.if@2', 2,
   'Qualify against a threshold', 'Compare the lead budget against a confirmed inclusive threshold.',
   '["desktop","api"]'::jsonb,
   '{"schema_version":"flowforge.arg/1","type":"object","additionalProperties":false,"required":["field","operator","value"],"properties":{"field":{"type":"string","minLength":1,"maxLength":60,"x-reference-only":true,"x-value-sources":["confirmed_literal"]},"operator":{"type":"string","enum":["gt","gte","lt","lte","eq"]},"value":{"type":["integer","string"],"x-reference-only":true,"x-value-sources":["confirmed_literal","confirmed_answer"]}}}'::jsonb,
   '{"true":"any","false":"any"}'::jsonb, '2026-12-23', 'flowforge.arg/1'),
  ('bbbbbbbb-0000-4000-8000-000000000210', 'lead-qualification', 'slack.post', 'slack.post@2', 2,
   'Notify sales', 'Post a reviewed message to the approved sales channel.',
   '["desktop","api"]'::jsonb,
   '{"schema_version":"flowforge.arg/1","type":"object","additionalProperties":false,"required":["target","text"],"properties":{"target":{"type":"string","minLength":1,"maxLength":200,"x-reference-only":true,"x-value-sources":["confirmed_literal","variable_source"]},"text":{"type":"string","minLength":1,"maxLength":2000,"x-reference-only":true,"x-value-sources":["confirmed_literal"]}}}'::jsonb,
   '{"message":"string"}'::jsonb, '2026-12-23', 'flowforge.arg/1'),
  ('bbbbbbbb-0000-4000-8000-000000000211', 'lead-qualification', 'finish', 'finish@2', 2,
   'Finish the run', 'End the run without a further effect.',
   '["desktop","api"]'::jsonb,
   '{"schema_version":"flowforge.arg/1","type":"object","additionalProperties":false,"properties":{}}'::jsonb,
   '{}'::jsonb, '2026-12-23', 'flowforge.arg/1')
on conflict (app, op, version) do nothing;

-- Append-only decisions: a confirmed value cites the authenticated user decision
-- that produced it. A later decision supersedes by reference; both rows remain.
create table if not exists app.proposal_decisions (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null,
  analysis_id uuid not null,
  field_name text not null check (char_length(field_name) between 1 and 80),
  origin text not null check (origin in ('confirmed_literal', 'confirmed_answer')),
  value jsonb,
  currency text check (currency is null or currency ~ '^[A-Z]{3}$'),
  actor_user_id uuid not null references auth.users (id) on delete cascade,
  revision integer not null check (revision > 0),
  superseded_by uuid,
  created_at timestamptz not null default now(),
  unique (analysis_id, field_name, revision),
  foreign key (analysis_id, workspace_id) references app.analyses (id, workspace_id) on delete cascade
);

create index if not exists proposal_decisions_analysis_idx
  on app.proposal_decisions (analysis_id, field_name, revision desc);

alter table app.proposal_decisions enable row level security;
alter table app.proposal_decisions force row level security;

drop policy if exists decisions_api_select on app.proposal_decisions;
create policy decisions_api_select on app.proposal_decisions for select to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists decisions_api_insert on app.proposal_decisions;
create policy decisions_api_insert on app.proposal_decisions for insert to flowforge_api
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists decisions_api_update on app.proposal_decisions;
create policy decisions_api_update on app.proposal_decisions for update to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()))
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));

grant select, insert, update on app.proposal_decisions to flowforge_api;
revoke all on app.proposal_decisions from anon;
revoke all on app.proposal_decisions from authenticated;

-- Quarantine drafts that pinned a legacy shallow schema. They stay editable.
update app.proposals p
   set state = 'needs_manual',
       issues = coalesce(p.issues, '[]'::jsonb) || jsonb_build_array(jsonb_build_object(
         'code', 'schema_upgraded',
         'message', 'This draft references a legacy capability schema; confirm its arguments again.'
       ))
 where p.state = 'draft'
   and not coalesce(p.issues, '[]'::jsonb) @> '[{"code":"schema_upgraded"}]'::jsonb
   and exists (
     select 1
     from jsonb_array_elements(coalesce(p.payload->'steps', '[]'::jsonb)) step
     join app.capabilities c on c.id::text = step->>'capability_id'
     where c.schema_version = 'legacy/0'
   );

-- Retrieval text for every new revision: eligibility never depends on a chunk,
-- but a member searching the catalog must still find the exact operation.
insert into app.catalog_chunks (id, capability_id, chunk_index, lexical_document)
values
  ('bbbbbbbb-0000-4000-8000-000000000401', 'bbbbbbbb-0000-4000-8000-000000000107', 0,
   'Read an approved uploaded or connected document. The file argument references an approved source; a missing reference blocks the step.'),
  ('bbbbbbbb-0000-4000-8000-000000000402', 'bbbbbbbb-0000-4000-8000-000000000108', 0,
   'Invoice extraction reads supplier code, invoice id, issue date, currency and amount in minor units. Amounts are integer cents; a missing currency blocks the step. Arguments are closed and versioned.'),
  ('bbbbbbbb-0000-4000-8000-000000000403', 'bbbbbbbb-0000-4000-8000-000000000109', 0,
   'The ledger sheet append writes one typed row with supplier code, invoice id, issue date, currency and amount in minor units. The target is a confirmed sheet reference and unknown row keys are refused.'),
  ('bbbbbbbb-0000-4000-8000-000000000404', 'bbbbbbbb-0000-4000-8000-000000000110', 0,
   'A condition compares a confirmed field to a confirmed threshold with gt, gte, lt, lte or eq. A threshold must be answered by a human; one example amount is evidence, never a policy.'),
  ('bbbbbbbb-0000-4000-8000-000000000405', 'bbbbbbbb-0000-4000-8000-000000000111', 0,
   'The finance notification posts a reviewed message to a confirmed channel reference. Model text cannot choose the channel or bypass review.'),
  ('bbbbbbbb-0000-4000-8000-000000000406', 'bbbbbbbb-0000-4000-8000-000000000112', 0,
   'Finish the invoice run without a further effect. No arguments are accepted.'),
  ('bbbbbbbb-0000-4000-8000-000000000407', 'bbbbbbbb-0000-4000-8000-000000000207', 0,
   'Lead capture reads email, company, budget in minor units and currency from the approved inbound event reference.'),
  ('bbbbbbbb-0000-4000-8000-000000000408', 'bbbbbbbb-0000-4000-8000-000000000208', 0,
   'The lead ledger append writes email, company, budget in minor units and currency. Email must look like an email; currency is a three-letter code.'),
  ('bbbbbbbb-0000-4000-8000-000000000409', 'bbbbbbbb-0000-4000-8000-000000000209', 0,
   'Qualify a lead by comparing the budget against a human-confirmed threshold using gt, gte, lt, lte or eq.'),
  ('bbbbbbbb-0000-4000-8000-000000000410', 'bbbbbbbb-0000-4000-8000-000000000210', 0,
   'Notify sales through a confirmed channel reference with a reviewed message; a model cannot choose the recipient.'),
  ('bbbbbbbb-0000-4000-8000-000000000411', 'bbbbbbbb-0000-4000-8000-000000000211', 0,
   'Finish the lead run without a further effect. No arguments are accepted.')
on conflict (id) do nothing;


