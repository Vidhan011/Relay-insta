-- An unset author follows the owner of the verified post.
ALTER TABLE story_comments ADD COLUMN commenter_id TEXT REFERENCES accounts(id);
