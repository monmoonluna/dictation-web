"""Where the API is mounted.

Its own module so both `app.main` (which mounts the router there) and the
endpoints (which build self-referencing URLs like a lesson's `audio_url`) can
read one value. Importing it from `app.main` would be a cycle: main imports the
router, which imports the endpoints.
"""

API_PREFIX = "/api/v1"
