// First start only: the API gets its own user that can touch nothing but the game database.
db.getSiblingDB("cloudracer").createUser({
  user: "game-api", pwd: process.env.APP_PASSWORD, roles: [{ role: "readWrite", db: "cloudracer" }],
});
