-- B14 · Reviewed reference cards for the invoice-intake and lead-qualification
-- workflows. Insert-only: a published revision is never edited in place, a new
-- version is added instead.

insert into app.capabilities
  (id, app, key, op, version, title, description, profiles, input_schema, output_schema, doc_version)
values
  ('bbbbbbbb-0000-4000-8000-000000000101', 'invoice-intake', 'input.document', 'input.document@1', 1,
   'Read a document', 'Open an approved uploaded or connected PDF as the invoice source.',
   '["desktop","api"]'::jsonb, '{"file":"reference"}'::jsonb, '{"file":"file_ref"}'::jsonb, '2026-12-01'),
  ('bbbbbbbb-0000-4000-8000-000000000102', 'invoice-intake', 'invoice.extract', 'invoice.extract@1', 1,
   'Extract invoice fields', 'Extract supplier code, invoice id, issue date, currency and amount in minor units.',
   '["desktop","api"]'::jsonb, '{"file":"file_ref","schema":"usd_invoice"}'::jsonb,
   '{"supplier_code":"string","invoice_id":"string","issue_date":"date","currency":"string","amount_minor":"integer"}'::jsonb,
   '2026-12-01'),
  ('bbbbbbbb-0000-4000-8000-000000000202', 'invoice-intake', 'invoice.extract', 'invoice.extract@2', 2,
   'Extract invoice fields (v2)', 'Same fields with a stricter currency requirement; a missing currency blocks extraction.',
   '["desktop","api"]'::jsonb, '{"file":"file_ref","schema":"usd_invoice"}'::jsonb,
   '{"supplier_code":"string","invoice_id":"string","issue_date":"date","currency":"string","amount_minor":"integer"}'::jsonb,
   '2026-12-10'),
  ('bbbbbbbb-0000-4000-8000-000000000103', 'invoice-intake', 'sheets.append', 'sheets.append@1', 1,
   'Append a ledger row', 'Append one typed row to the approved ledger sheet through the local connector stub.',
   '["desktop","api"]'::jsonb, '{"target":"string","fields":"array"}'::jsonb, '{"row":"string"}'::jsonb, '2026-12-01'),
  ('bbbbbbbb-0000-4000-8000-000000000104', 'invoice-intake', 'condition.if', 'condition.if@1', 1,
   'Conditional branch', 'Compare a typed value against a confirmed literal and branch on the result.',
   '["desktop","api"]'::jsonb, '{"predicate":"object"}'::jsonb, '{"true":"any","false":"any"}'::jsonb, '2026-12-01'),
  ('bbbbbbbb-0000-4000-8000-000000000105', 'invoice-intake', 'slack.post', 'slack.post@1', 1,
   'Notify finance', 'Post a reviewed message to the approved finance channel.',
   '["desktop","api"]'::jsonb, '{"target":"string","text":"string"}'::jsonb, '{"message":"string"}'::jsonb, '2026-12-01'),
  ('bbbbbbbb-0000-4000-8000-000000000106', 'invoice-intake', 'finish', 'finish@1', 1,
   'Finish the run', 'End the run without a further effect.',
   '["desktop","api"]'::jsonb, '{}'::jsonb, '{}'::jsonb, '2026-12-01'),
  ('bbbbbbbb-0000-4000-8000-000000000201', 'lead-qualification', 'lead.capture', 'lead.capture@1', 1,
   'Capture a lead', 'Read the inbound lead fields from the approved form event.',
   '["desktop","api"]'::jsonb, '{"event":"event_ref"}'::jsonb,
   '{"email":"string","company":"string","budget_minor":"integer","currency":"string"}'::jsonb, '2026-12-01'),
  ('bbbbbbbb-0000-4000-8000-000000000203', 'lead-qualification', 'sheets.append', 'sheets.append@1', 1,
   'Append a lead row', 'Append one typed lead row to the approved sheet.',
   '["desktop","api"]'::jsonb, '{"target":"string","fields":"array"}'::jsonb, '{"row":"string"}'::jsonb, '2026-12-01'),
  ('bbbbbbbb-0000-4000-8000-000000000204', 'lead-qualification', 'condition.if', 'condition.if@1', 1,
   'Qualify against a threshold', 'Compare the lead budget against a confirmed inclusive threshold.',
   '["desktop","api"]'::jsonb, '{"predicate":"object"}'::jsonb, '{"true":"any","false":"any"}'::jsonb, '2026-12-01'),
  ('bbbbbbbb-0000-4000-8000-000000000205', 'lead-qualification', 'slack.post', 'slack.post@1', 1,
   'Notify sales', 'Post a reviewed message to the approved sales channel.',
   '["desktop","api"]'::jsonb, '{"target":"string","text":"string"}'::jsonb, '{"message":"string"}'::jsonb, '2026-12-01'),
  ('bbbbbbbb-0000-4000-8000-000000000206', 'lead-qualification', 'finish', 'finish@1', 1,
   'Finish the run', 'End the run without a further effect.',
   '["desktop","api"]'::jsonb, '{}'::jsonb, '{}'::jsonb, '2026-12-01')
on conflict (app, op, version) do nothing;

insert into app.catalog_chunks (id, capability_id, chunk_index, lexical_document)
values
  ('bbbbbbbb-0000-4000-8000-000000000301', 'bbbbbbbb-0000-4000-8000-000000000102', 0,
   'Invoice extraction reads supplier code, invoice id, issue date, currency and amount minor units. Amounts are integer cents; a missing currency blocks the step.'),
  ('bbbbbbbb-0000-4000-8000-000000000302', 'bbbbbbbb-0000-4000-8000-000000000103', 0,
   'The sheet append writes one ledger row with the business key supplier code and invoice id. It never writes twice for the same key.'),
  ('bbbbbbbb-0000-4000-8000-000000000303', 'bbbbbbbb-0000-4000-8000-000000000104', 0,
   'A condition compares a referenced value to a confirmed literal. A threshold must be answered by a human; one example amount is evidence, never a policy.'),
  ('bbbbbbbb-0000-4000-8000-000000000304', 'bbbbbbbb-0000-4000-8000-000000000105', 0,
   'The finance notification posts an approved message. A connection supplies authorization; no token is ever proposed as a value.'),
  ('bbbbbbbb-0000-4000-8000-000000000305', 'bbbbbbbb-0000-4000-8000-000000000201', 0,
   'Lead capture reads email, company, budget in minor units and currency from the approved inbound event. The next lead supplies its own values.')
on conflict (id) do nothing;
