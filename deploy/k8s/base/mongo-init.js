// Eseguito solo su una cartella dati vuota: l'utente di Girder ha readWrite sul suo database, non root.
db.getSiblingDB("admin").createUser({
  user: "girder", pwd: process.env.MONGO_PASSWORD, roles: [{ role: "readWrite", db: "girder" }],
});
