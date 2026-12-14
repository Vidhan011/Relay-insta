-- Connections made with the removed Meta OAuth login hold an OAuth token, not an Instagram
-- password. instagrapi cannot use them, so flag them so Integrations asks for a reconnect.
UPDATE connections SET refresh_error='This account was connected with the old Meta login, which RELAY no longer uses. Reconnect it under Integrations with its Instagram username and password.'
WHERE login_method IS NOT 'instagram';
