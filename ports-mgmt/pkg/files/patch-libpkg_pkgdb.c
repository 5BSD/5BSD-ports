--- libpkg/pkgdb.c.orig
+++ libpkg/pkgdb.c
@@ -240,6 +240,107 @@
 	}
 
 	sqlite3_result_int(ctx, ret);
+}
+
+/*
+ * 5BSD: pkg 2.9.4 as shipped by 5BSD from 2026-10-21 (5BSD-ports c7b6346bd74)
+ * moved the database to its own schema 1000, which rebuilt pkg_lua_script
+ * with a position column and PRIMARY KEY(package_id, type, position).  Stock
+ * pkg refuses that schema.  5BSD's pkg is back on FreeBSD's schema and keeps
+ * the order of the Lua scripts of one package and phase by their rowid
+ * (pkgdb_load_lua_scripts), so take such a database back to FreeBSD's layout
+ * once, in one transaction:
+ *  - rows are inserted in (package, type, position) order, which gives each
+ *    package's scripts increasing rowids in their recorded order;
+ *  - schema 1000 allowed one package to hold the same body more than once,
+ *    which FreeBSD's UNIQUE(package_id, lua_script_id) does not: the k-th
+ *    repeat (k > 0) becomes its own body with a trailing Lua comment
+ *    "-- pkg-dup:k", so no script is lost and the script still behaves the
+ *    same;
+ *  - FreeBSD's pkg_lua_script_package_id index, which schema 1000 dropped,
+ *    is created again.
+ * Keep this on every pkg update: a machine still at schema 1000 that skips a
+ * release must still be converted (5bsd-designs/pkg-schema-realign.md).
+ */
+#define PKG_5BSD_DBVERSION	1000
+
+static int
+pkgdb_downgrade_5bsd(struct pkgdb *db, int64_t *versionp)
+{
+	static const char sql[] = ""
+	"ALTER TABLE pkg_lua_script RENAME TO pkg_lua_script_5bsd;"
+	"CREATE TABLE pkg_lua_script_5bsd_dup AS "
+		"SELECT package_id, type, position, lua_script_id, "
+		"row_number() OVER (PARTITION BY package_id, lua_script_id "
+		"ORDER BY type, position) - 1 AS k "
+		"FROM pkg_lua_script_5bsd;"
+	"INSERT OR IGNORE INTO lua_script(lua_script) "
+		"SELECT s.lua_script || char(10) || '-- pkg-dup:' || d.k "
+		"FROM pkg_lua_script_5bsd_dup AS d "
+		"JOIN lua_script AS s USING(lua_script_id) WHERE d.k > 0;"
+	"CREATE TABLE pkg_lua_script ("
+		"package_id INTEGER NOT NULL REFERENCES packages(id)"
+		"  ON DELETE CASCADE ON UPDATE CASCADE,"
+		"lua_script_id INTEGER NOT NULL REFERENCES lua_script(lua_script_id)"
+		"  ON DELETE RESTRICT ON UPDATE RESTRICT,"
+		"type INTEGER,"
+		"UNIQUE(package_id, lua_script_id)"
+	");"
+	"INSERT INTO pkg_lua_script(package_id, lua_script_id, type) "
+		"SELECT d.package_id, "
+		"CASE WHEN d.k = 0 THEN d.lua_script_id ELSE "
+		"(SELECT l.lua_script_id FROM lua_script AS l WHERE l.lua_script = "
+		"s.lua_script || char(10) || '-- pkg-dup:' || d.k) END, "
+		"d.type "
+		"FROM pkg_lua_script_5bsd_dup AS d "
+		"JOIN lua_script AS s USING(lua_script_id) "
+		"ORDER BY d.package_id, d.type, d.position;"
+	"DROP TABLE pkg_lua_script_5bsd_dup;"
+	"DROP TABLE pkg_lua_script_5bsd;"
+	"CREATE INDEX pkg_lua_script_package_id ON pkg_lua_script(package_id);"
+	"PRAGMA user_version = 42;";
+	int64_t has_position = 0;
+
+	if (sqlite3_db_readonly(db->sqlite, "main")) {
+		pkg_emit_error("The database is outdated and "
+		    "opened readonly");
+		return (EPKG_FATAL);
+	}
+	if (pkgdb_transaction_begin_sqlite(db->sqlite, NULL) != EPKG_OK)
+		return (EPKG_FATAL);
+	/*
+	 * Another pkg may have converted the database between our first
+	 * look and BEGIN IMMEDIATE: decide again under the write lock.
+	 */
+	if (get_pragma(db->sqlite, "PRAGMA user_version;", versionp,
+	    false) != EPKG_OK) {
+		pkgdb_transaction_rollback_sqlite(db->sqlite, NULL);
+		return (EPKG_FATAL);
+	}
+	if (*versionp != PKG_5BSD_DBVERSION) {
+		pkgdb_transaction_rollback_sqlite(db->sqlite, NULL);
+		return (EPKG_OK);
+	}
+	if (get_pragma(db->sqlite, "SELECT count(*) FROM "
+	    "pragma_table_info('pkg_lua_script') WHERE name = 'position';",
+	    &has_position, false) != EPKG_OK || has_position != 1) {
+		pkgdb_transaction_rollback_sqlite(db->sqlite, NULL);
+		pkg_emit_error("database version %d has an unknown layout, "
+		    "refusing to convert it to version %d",
+		    PKG_5BSD_DBVERSION, DBVERSION);
+		return (EPKG_FATAL);
+	}
+	if (sql_exec(db->sqlite, sql) != EPKG_OK) {
+		pkgdb_transaction_rollback_sqlite(db->sqlite, NULL);
+		return (EPKG_FATAL);
+	}
+	if (pkgdb_transaction_commit_sqlite(db->sqlite, NULL) != EPKG_OK)
+		return (EPKG_FATAL);
+	*versionp = DBVERSION;
+	/* On stderr, so the output of the command that converted is kept. */
+	pkg_emit_error("converted the package database from 5BSD schema "
+	    "%d to version %d", PKG_5BSD_DBVERSION, DBVERSION);
+	return (EPKG_OK);
 }
 
 static int
@@ -268,6 +369,15 @@
 	if (db_version == 0)
 		return (pkgdb_init(db->sqlite));
 
+	if (db_version == PKG_5BSD_DBVERSION) {
+		/* Sets db_version to what is there afterwards. */
+		if (pkgdb_downgrade_5bsd(db, &db_version) != EPKG_OK)
+			return (EPKG_FATAL);
+	}
+
+	if (db_version == DBVERSION)
+		return (EPKG_OK);
+
 	if (db_version > DBVERSION) {
 		if (db_version / 1000 <= DB_SCHEMA_MAJOR) {
 			/* VIEWS and TRIGGERS used as compatibility hack */
@@ -1089,7 +1199,7 @@
 	    false) != EPKG_OK)
 		return (false);
 
-	return (db_version < DBVERSION);
+	return (db_version < DBVERSION || db_version == PKG_5BSD_DBVERSION);
 }
 
 /*
@@ -1857,20 +1967,29 @@
 
 	stmt = STMT(s);
 	sqlite3_reset(stmt);
+	if (nargs != (size_t)sqlite3_bind_parameter_count(stmt)) {
+		pkg_emit_error("prepared statement %d argument count mismatch", s);
+		return (SQLITE_MISUSE);
+	}
+	retcode = sqlite3_clear_bindings(stmt);
+	if (retcode != SQLITE_OK)
+		return (retcode);
 
 	for (i = 0; i < nargs; ++i) {
 		int bind_index = (int)i + 1;
 		switch (args[i].type) {
 		case ARG_TEXT:
-			sqlite3_bind_text(stmt, bind_index, args[i].v.text, -1, SQLITE_STATIC);
+			retcode = sqlite3_bind_text(stmt, bind_index, args[i].v.text, -1, SQLITE_STATIC);
 			break;
 		case ARG_INT64:
-			sqlite3_bind_int64(stmt, bind_index, args[i].v.i64);
+			retcode = sqlite3_bind_int64(stmt, bind_index, args[i].v.i64);
 			break;
 		default:
 			pkg_emit_error("unexpected type: %d\n", args[i].type);
 			return (SQLITE_MISUSE);
 		}
+		if (retcode != SQLITE_OK)
+			return (retcode);
 	}
 
 	if (ctx.debug_level >= 4) {
@@ -2116,7 +2235,6 @@
 			SQL_ARG(dir->gname),
 			SQL_ARG(dir->perm),
 			SQL_ARG(dir->fflags),
-			SQL_ARG(dir->time[1].tv_sec),
 		};
 		if (run_prstmt(DIRS1, args, NELEM(args)) != SQLITE_DONE) {
 			ERROR_STMT_SQLITE(s, STMT(DIRS1));
