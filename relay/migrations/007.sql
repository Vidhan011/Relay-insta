-- The signed-media fetch log belonged to the removed media gateway. Publishing goes
-- through instagrapi now, so nothing writes this table any more.
DROP TABLE IF EXISTS media_fetches;
