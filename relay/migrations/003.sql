ALTER TABLE assets ADD COLUMN rights_basis TEXT NOT NULL DEFAULT 'unspecified' CHECK(rights_basis IN ('unspecified','owned','licensed'));
ALTER TABLE assets ADD COLUMN disclosure_mode TEXT NOT NULL DEFAULT 'required' CHECK(disclosure_mode IN ('required','not_applicable'));
UPDATE assets SET rights_basis='licensed' WHERE rights_until IS NOT NULL;
