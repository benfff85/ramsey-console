package com.setminusx.ramsey.console;

import jakarta.annotation.PostConstruct;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;
import org.springframework.transaction.support.TransactionTemplate;
import tools.jackson.databind.json.JsonMapper;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.*;
import java.util.concurrent.atomic.AtomicLong;

/**
 * The console's SQLite store. One row per family (a compact list row plus the full detail document), one per host,
 * one per day of compute, a count snapshot per collection, and an event log (status changes the collector noticed,
 * plus anything a worker posts). A collection rewrites only the families whose document changed, so a quiet
 * five-minute cycle writes a few kilobytes.
 */
@Component
public class Store {

    private static final Logger log = LoggerFactory.getLogger(Store.class);

    /** More status changes than this in one collection are logged as one bulk event. */
    private static final int BULK_EVENTS = 300;

    /**
     * The collector's status vocabulary. When a snapshot's model differs from the stored one, families are relabelled
     * without a status event each (2: 5%-sampled trees became "solved" instead of "closed / sample").
     */
    static final String MODEL_KEY = "model";

    /** List-row fields copied from the collector's family document. */
    private static final List<String> ROW_FIELDS = List.of("name", "n", "parts", "cls", "status", "cert", "cpu_s",
            "last_t", "closed_t", "techniques", "hosts", "running", "claimed", "queued", "group", "orbits", "fixed", "mult",
            "parent", "cert_source", "via");

    private final JdbcTemplate jdbc;
    private final TransactionTemplate tx;
    private final JsonMapper json;
    private final AtomicLong version = new AtomicLong();

    public Store(JdbcTemplate jdbc, TransactionTemplate tx, JsonMapper json) {
        this.jdbc = jdbc;
        this.tx = tx;
        this.json = json;
    }

    @PostConstruct
    void schema() {
        jdbc.execute("""
                CREATE TABLE IF NOT EXISTS family (
                  name TEXT PRIMARY KEY, n INTEGER, cls TEXT, status TEXT, cert TEXT,
                  row_json TEXT NOT NULL, detail_json TEXT NOT NULL, hash TEXT NOT NULL, changed_t TEXT NOT NULL)""");
        jdbc.execute("""
                CREATE TABLE IF NOT EXISTS host (
                  id TEXT PRIMARY KEY, source TEXT NOT NULL, json TEXT NOT NULL, last_seen TEXT NOT NULL)""");
        jdbc.execute("CREATE TABLE IF NOT EXISTS daily (day TEXT PRIMARY KEY, json TEXT NOT NULL)");
        jdbc.execute("CREATE TABLE IF NOT EXISTS snapshot (t TEXT PRIMARY KEY, json TEXT NOT NULL)");
        jdbc.execute("""
                CREATE TABLE IF NOT EXISTS event (
                  id INTEGER PRIMARY KEY AUTOINCREMENT, t TEXT NOT NULL, source TEXT NOT NULL, kind TEXT NOT NULL,
                  family TEXT, host TEXT, json TEXT NOT NULL)""");
        jdbc.execute("CREATE INDEX IF NOT EXISTS event_family ON event(family)");
        jdbc.execute("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT NOT NULL)");
        // every candidate colouring ever reported, so each discovery is logged exactly once
        jdbc.execute("""
                CREATE TABLE IF NOT EXISTS candidate (
                  family TEXT NOT NULL, source TEXT NOT NULL, t TEXT, first_seen TEXT NOT NULL,
                  PRIMARY KEY (family, source))""");
        // the below-282 test: ~64,000 small families, one plain row each, kept apart from the 282-286 families
        jdbc.execute("""
                CREATE TABLE IF NOT EXISTS below282 (
                  name TEXT PRIMARY KEY, n INTEGER NOT NULL, parts INTEGER NOT NULL, outcome TEXT NOT NULL, cpu_s REAL NOT NULL,
                  host TEXT, t TEXT, recounted INTEGER NOT NULL)""");
        jdbc.execute("CREATE INDEX IF NOT EXISTS below282_outcome ON below282(outcome, n)");
        String v = meta("version");
        version.set(v == null ? 0 : Long.parseLong(v));
    }

    public long version() {
        return version.get();
    }

    private long bump() {
        long v = version.incrementAndGet();
        putMeta("version", Long.toString(v));
        return v;
    }

    // ------------------------------------------------------------------ meta

    public String meta(String k) {
        List<String> r = jdbc.queryForList("SELECT v FROM meta WHERE k = ?", String.class, k);
        return r.isEmpty() ? null : r.getFirst();
    }

    public void putMeta(String k, String v) {
        jdbc.update("INSERT INTO meta(k, v) VALUES(?, ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v", k, v);
    }

    // Failed collections do not call ingest successfully, so invalidate cached summaries explicitly.
    void collectionStatus(Map<String, Object> status) {
        putMeta("collector", json.writeValueAsString(status));
        if (Boolean.FALSE.equals(status.get("ok"))) {
            bump();
        }
    }

    // ------------------------------------------------------------------ collector ingest

    public record IngestResult(int families, int changed, int events, long version) {
    }

    @SuppressWarnings("unchecked")
    public IngestResult ingest(Map<String, Object> snap) {
        String now = Instant.now().truncatedTo(ChronoUnit.SECONDS).toString();
        List<Map<String, Object>> fams = (List<Map<String, Object>>) snap.getOrDefault("families", List.of());
        Map<String, String[]> old = new HashMap<>();
        jdbc.query("SELECT name, hash, status, cert, row_json FROM family", rs -> {
            old.put(rs.getString(1), new String[]{rs.getString(2), rs.getString(3), rs.getString(4), rs.getString(5)});
        });
        // The research inventory grows. A partial export must never remove previously seen families.
        Set<String> seen = new HashSet<>();
        for (Map<String, Object> f : fams) {
            if (!(f.get("name") instanceof String name) || name.isBlank() || !seen.add(name)) {
                throw new IllegalArgumentException("Missing or duplicate family name. Keeping the previous snapshot.");
            }
        }
        if (!seen.containsAll(old.keySet())) {
            throw new IllegalArgumentException("Incomplete family snapshot. Keeping the previous snapshot.");
        }
        if (snap.get("ledger") instanceof Map<?, ?> ledger && ledger.get("rows") instanceof Number count) {
            String previous = meta("ledger");
            Object before = previous == null ? null : json.readValue(previous, Map.class).get("rows");
            if (count.intValue() > seen.size() || (before instanceof Number n && count.intValue() < n.intValue())) {
                throw new IllegalArgumentException("Incomplete research ledger. Keeping the previous snapshot.");
            }
        }
        boolean first = old.isEmpty();
        String model = String.valueOf(snap.getOrDefault("model", "1"));
        boolean relabel = !first && !model.equals(Objects.requireNonNullElse(meta(MODEL_KEY), "1"));
        int[] changed = {0};
        int[] events = {0};
        List<Map<String, Object>> pending = new ArrayList<>();
        long v = tx.execute(st -> {
            for (Map<String, Object> f : fams) {
                String name = (String) f.get("name");
                String detail = json.writeValueAsString(f);
                String hash = sha1(detail);
                String[] prev = old.get(name);
                String summary = json.writeValueAsString(row(f));
                if (prev != null && prev[0].equals(hash)) {
                    // A new list projection can change even if the source document hasn't changed.
                    if (!summary.equals(prev[3])) {
                        jdbc.update("UPDATE family SET row_json = ? WHERE name = ?", summary, name);
                        changed[0]++;
                    }
                    continue;
                }
                jdbc.update("""
                                INSERT INTO family(name, n, cls, status, cert, row_json, detail_json, hash, changed_t)
                                VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)
                                ON CONFLICT(name) DO UPDATE SET n = excluded.n, cls = excluded.cls, status = excluded.status,
                                  cert = excluded.cert, row_json = excluded.row_json, detail_json = excluded.detail_json,
                                  hash = excluded.hash, changed_t = excluded.changed_t""",
                        name, f.get("n"), f.get("cls"), f.get("status"), f.get("cert"),
                        summary, detail, hash, now);
                changed[0]++;
                String status = String.valueOf(f.get("status"));
                String cert = String.valueOf(f.get("cert"));
                if (!first && (prev == null || !prev[1].equals(status) || !prev[2].equals(cert))) {
                    Map<String, Object> e = new LinkedHashMap<>();
                    e.put("t", now);
                    e.put("kind", "status");
                    e.put("family", name);
                    e.put("n", f.get("n"));
                    e.put("from", prev == null ? null : prev[1]);
                    e.put("to", status);
                    e.put("cert_from", prev == null ? null : prev[2]);
                    e.put("cert_to", cert);
                    e.put("host", statusHost(f, status));
                    pending.add(e);
                }
            }
            // a change to the collector itself can move hundreds of families at once: log that as one event
            if (relabel) {
                Map<String, Object> e = new LinkedHashMap<>();
                e.put("t", now);
                e.put("kind", "bulk");
                e.put("result", pending.size() + " families relabelled");
                e.put("detail", "the console's status names changed (model " + model + "); no family's proof changed");
                insertEvent(now, "collector", "bulk", null, null, e);
                events[0] = 1;
            } else if (pending.size() > BULK_EVENTS) {
                Map<String, Object> e = new LinkedHashMap<>();
                e.put("t", now);
                e.put("kind", "bulk");
                e.put("result", pending.size() + " families changed status at once");
                e.put("detail", "usually a change in how the collector reads the results");
                insertEvent(now, "collector", "bulk", null, null, e);
                events[0] = 1;
            } else {
                for (Map<String, Object> e : pending) {
                    insertEvent(now, "collector", "status", (String) e.get("family"), (String) e.get("host"), e);
                }
                events[0] = pending.size();
            }
            events[0] += ingestCandidates(fams, now);
            ingestHosts((List<Map<String, Object>>) snap.getOrDefault("hosts", List.of()), now);
            for (Map<String, Object> d : (List<Map<String, Object>>) snap.getOrDefault("history", List.of())) {
                jdbc.update("INSERT INTO daily(day, json) VALUES(?, ?) ON CONFLICT(day) DO UPDATE SET json = excluded.json",
                        d.get("day"), json.writeValueAsString(d));
            }
            jdbc.update("INSERT OR REPLACE INTO snapshot(t, json) VALUES(?, ?)", now, json.writeValueAsString(counts(fams)));
            putMeta("generated", String.valueOf(snap.get("generated")));
            putMeta("vast", json.writeValueAsString(snap.getOrDefault("vast", Map.of())));
            putMeta("passes", json.writeValueAsString(snap.getOrDefault("passes", List.of())));
            // the optional Z1 panel: the collector allowlists it; an older collector sends none, which clears it
            putMeta("toeplitz", json.writeValueAsString(snap.getOrDefault("toeplitz", Map.of())));
            // the work on smaller families inside the open ones (12-24); an older collector sends none, which clears it
            putMeta("orbit", json.writeValueAsString(snap.getOrDefault("orbit", Map.of())));
            putMeta("candidates", json.writeValueAsString(snap.getOrDefault("candidates", List.of())));
            putMeta("ledger", json.writeValueAsString(snap.getOrDefault("ledger", Map.of())));
            putMeta("warnings", json.writeValueAsString(snap.getOrDefault("warnings", List.of())));
            putMeta("coverage", json.writeValueAsString(snap.getOrDefault("coverage", Map.of())));
            putMeta(MODEL_KEY, model);
            ingestBelow(snap);
            return bump();
        });
        return new IngestResult(fams.size(), changed[0], events[0], v);
    }

    /** The below-282 test's rows (name, n, parts, outcome, cpu_s, host, t, recounted): only changed ones are written. A
     *  snapshot without them keeps what was seen. */
    @SuppressWarnings("unchecked")
    private void ingestBelow(Map<String, Object> snap) {
        if (!(snap.get("below282") instanceof Map<?, ?> summary) || !(snap.get("below282_rows") instanceof List<?> rows)) {
            return;
        }
        Map<String, List<Object>> old = new HashMap<>();
        jdbc.query("SELECT name, outcome, cpu_s, recounted FROM below282", rs -> {
            old.put(rs.getString(1), List.of(rs.getString(2), rs.getDouble(3), rs.getInt(4)));
        });
        List<Object[]> batch = new ArrayList<>();
        for (List<Object> r : (List<List<Object>>) rows) {
            int recounted = Boolean.TRUE.equals(r.get(7)) ? 1 : 0;
            double cpu = ((Number) r.get(4)).doubleValue();
            if (!List.of(r.get(3), cpu, recounted).equals(old.get((String) r.get(0)))) {
                batch.add(new Object[]{r.get(0), r.get(1), r.get(2), r.get(3), cpu, r.get(5), r.get(6), recounted});
            }
        }
        jdbc.batchUpdate("""
                INSERT INTO below282(name, n, parts, outcome, cpu_s, host, t, recounted) VALUES(?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(name) DO UPDATE SET n = excluded.n, parts = excluded.parts, outcome = excluded.outcome,
                  cpu_s = excluded.cpu_s, host = excluded.host, t = excluded.t, recounted = excluded.recounted""", batch);
        putMeta("below282", json.writeValueAsString(summary));
    }

    /** One page of the below-282 families, with the number that match. */
    public Map<String, Object> below(String outcome, String size, Integer nmin, Integer nmax, String q, String sort,
                                     int offset, int limit) {
        StringBuilder where = new StringBuilder(" WHERE 1 = 1");
        List<Object> args = new ArrayList<>();
        if (outcome != null && !outcome.isBlank()) {
            where.append(" AND outcome = ?");
            args.add(outcome);
        }
        if ("small".equals(size) || "large".equals(size)) {
            where.append("small".equals(size) ? " AND parts <= 100" : " AND parts > 100");
        }
        if (nmin != null) {
            where.append(" AND n >= ?");
            args.add(nmin);
        }
        if (nmax != null) {
            where.append(" AND n <= ?");
            args.add(nmax);
        }
        if (q != null && !q.isBlank()) {
            where.append(" AND instr(lower(name), lower(?)) > 0");
            args.add(q.strip());
        }
        String order = switch (sort == null ? "" : sort) {
            case "parts" -> "parts DESC";
            case "cpu" -> "cpu_s DESC";
            case "last" -> "t DESC";
            case "name" -> "name";
            default -> "n DESC";
        };
        Integer total = jdbc.queryForObject("SELECT count(*) FROM below282" + where, Integer.class, args.toArray());
        args.add(limit);
        args.add(offset);
        List<Map<String, Object>> rows = jdbc.query("SELECT * FROM below282" + where + " ORDER BY " + order
                + ", name LIMIT ? OFFSET ?", (rs, i) -> {
            Map<String, Object> m = new LinkedHashMap<>();
            m.put("name", rs.getString("name"));
            m.put("n", rs.getInt("n"));
            m.put("parts", rs.getInt("parts"));
            m.put("outcome", rs.getString("outcome"));
            m.put("cpu_s", rs.getDouble("cpu_s"));
            m.put("host", rs.getString("host"));
            m.put("t", rs.getString("t"));
            m.put("recounted", rs.getInt("recounted") == 1);
            return m;
        }, args.toArray());
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("total", total);
        out.put("rows", rows);
        return out;
    }

    private static Map<String, Object> row(Map<String, Object> f) {
        Map<String, Object> row = new LinkedHashMap<>();
        for (String k : ROW_FIELDS) {
            Object v = f.get(k);
            if (v != null) {
                row.put(k, v);
            }
        }
        if (f.get("candidates") instanceof List<?> c && !c.isEmpty()) {
            row.put("candidate", true);
        }
        // the tree the collector selected (the certified one when there is one), never just the first listed
        Object trees = f.get("trees");
        Map<?, ?> t = trees instanceof List<?> l ? l.stream()
                .filter(x -> x instanceof Map<?, ?> m && Boolean.TRUE.equals(m.get("selected")))
                .map(x -> (Map<?, ?>) x).findFirst().orElse(null) : null;
        if (t != null && trees instanceof List<?> l) {
            Map<String, Object> tr = new LinkedHashMap<>();
            for (String k : List.of("nodes", "closed", "split", "pending", "cpu_s", "depth")) {
                tr.put(k, t.get(k));
            }
            tr.put("count", l.stream().filter(x -> x instanceof Map<?, ?> m && "tree".equals(m.get("kind"))).count());
            row.put("tree", tr);
        }
        return row;
    }

    /** One 'candidate' event per (family, source) the first time it is seen; never folded into a bulk event. */
    @SuppressWarnings("unchecked")
    private int ingestCandidates(List<Map<String, Object>> fams, String now) {
        int n = 0;
        for (Map<String, Object> f : fams) {
            for (Map<String, Object> c : (List<Map<String, Object>>) f.getOrDefault("candidates", List.of())) {
                String family = (String) f.get("name");
                String source = String.valueOf(c.get("source"));
                int added = jdbc.update("INSERT OR IGNORE INTO candidate(family, source, t, first_seen) VALUES(?, ?, ?, ?)",
                        family, source, c.get("t"), now);
                if (added == 1) {
                    Map<String, Object> e = new LinkedHashMap<>();
                    e.put("t", now);
                    e.put("kind", "candidate");
                    e.put("family", family);
                    e.put("n", f.get("n"));
                    e.put("host", c.get("host"));
                    e.put("reported_t", c.get("t"));
                    e.put("source", source);
                    e.put("result", "candidate colouring reported: independent verification required");
                    if (f.get("conflict") != null) {
                        e.put("conflict", f.get("conflict"));
                    }
                    insertEvent(now, "collector", "candidate", family, (String) c.get("host"), e);
                    n++;
                }
            }
        }
        return n;
    }

    /** The machine a status change happened on: the one now running it (or holding it in a batch), else the last
     *  one to finish a step on it. The last finished step alone named the M4 when the M1 started a pass (12-21). */
    @SuppressWarnings("unchecked")
    private static String statusHost(Map<String, Object> f, String status) {
        String key = "running".equals(status) ? "running" : "queued".equals(status) ? "claimed" : null;
        if (key != null && f.get(key) instanceof List<?> l && !l.isEmpty() && l.getFirst() != null) {
            return l.getFirst().toString();
        }
        if ("parked".equals(status)) {      // parked = a saved cube tree waits: the machine holding the latest one
            List<Map<String, Object>> ev = (List<Map<String, Object>>) f.getOrDefault("events", List.of());
            for (int i = ev.size() - 1; i >= 0; i--) {
                if ("tree".equals(ev.get(i).get("kind")) && ev.get(i).get("host") != null) {
                    return ev.get(i).get("host").toString();
                }
            }
        }
        return lastHost(f);
    }

    @SuppressWarnings("unchecked")
    private static String lastHost(Map<String, Object> f) {
        List<Map<String, Object>> ev = (List<Map<String, Object>>) f.getOrDefault("events", List.of());
        for (int i = ev.size() - 1; i >= 0; i--) {
            Object h = ev.get(i).get("host");
            if (h != null) {
                return h.toString();
            }
        }
        return null;
    }

    private static Map<String, Object> counts(List<Map<String, Object>> fams) {
        Map<String, Map<String, Integer>> byN = new TreeMap<>();
        for (Map<String, Object> f : fams) {
            String n = "wave 3".equals(f.get("cls")) ? String.valueOf(f.get("n")) : "other";
            Map<String, Integer> c = byN.computeIfAbsent(n, k -> new TreeMap<>());
            c.merge("status:" + f.get("status"), 1, Integer::sum);
            c.merge("cert:" + f.get("cert"), 1, Integer::sum);
            c.merge("total", 1, Integer::sum);
        }
        return Map.of("byN", byN);
    }

    @SuppressWarnings("unchecked")
    private void ingestHosts(List<Map<String, Object>> hosts, String now) {
        Set<String> seen = new HashSet<>();
        for (Map<String, Object> h : hosts) {
            String id = String.valueOf(h.get("id"));
            seen.add(id);
            List<Map<String, Object>> cur = jdbc.queryForList("SELECT source, last_seen FROM host WHERE id = ?", id);
            if (!cur.isEmpty() && "push".equals(cur.getFirst().get("source"))
                    && Instant.parse((String) cur.getFirst().get("last_seen")).isAfter(Instant.now().minusSeconds(900))) {
                continue;       // the host is phoning home itself: its own report wins while fresh
            }
            // an unreachable host keeps the time it was last seen
            String seenT = h.get("last_seen") instanceof String s ? s
                    : (!cur.isEmpty() ? (String) cur.getFirst().get("last_seen") : now);
            jdbc.update("""
                    INSERT INTO host(id, source, json, last_seen) VALUES(?, 'collector', ?, ?)
                    ON CONFLICT(id) DO UPDATE SET source = 'collector', json = excluded.json, last_seen = excluded.last_seen""",
                    id, json.writeValueAsString(h), seenT);
        }
        // a box the collector no longer lists has ended: keep it a day for the record, then drop it
        jdbc.query("SELECT id, json, source FROM host", rs -> {
            String id = rs.getString(1);
            if (!seen.contains(id) && "collector".equals(rs.getString(3))) {
                Map<String, Object> h = json.readValue(rs.getString(2), Map.class);
                if (!Boolean.FALSE.equals(h.get("online")) || !"ended".equals(h.get("phase"))) {
                    h.put("online", false);
                    h.put("phase", "ended");
                    jdbc.update("UPDATE host SET json = ? WHERE id = ?", json.writeValueAsString(h), id);
                }
            }
        });
        jdbc.update("DELETE FROM host WHERE last_seen < ?", Instant.now().minus(1, ChronoUnit.DAYS).toString());
    }

    // ------------------------------------------------------------------ reads

    public List<String> familyRows() {
        return jdbc.queryForList("SELECT row_json FROM family ORDER BY n, name", String.class);
    }

    public String familyDetail(String name) {
        List<String> r = jdbc.queryForList("SELECT detail_json FROM family WHERE name = ?", String.class, name);
        return r.isEmpty() ? null : r.getFirst();
    }

    public List<String> hosts() {
        return jdbc.queryForList("SELECT json FROM host ORDER BY id", String.class);
    }

    public List<Map<String, Object>> hostRows() {
        return jdbc.queryForList("SELECT id, source, json, last_seen FROM host ORDER BY id");
    }

    public List<String> events(int limit, String family) {
        if (family != null) {
            return jdbc.queryForList("SELECT json FROM event WHERE family = ? ORDER BY id DESC LIMIT ?", String.class,
                    family, limit);
        }
        return jdbc.queryForList("SELECT json FROM event ORDER BY id DESC LIMIT ?", String.class, limit);
    }

    public List<String> daily() {
        return jdbc.queryForList("SELECT json FROM daily ORDER BY day", String.class);
    }

    public List<Map<String, Object>> snapshots(String since) {
        return jdbc.queryForList("SELECT t, json FROM snapshot WHERE t >= ? ORDER BY t", since);
    }

    public List<Map<String, Object>> closureRows() {
        return jdbc.queryForList("SELECT n, cls, status, cert, row_json FROM family WHERE status IN ('closed', 'solved', 'refuted')");
    }

    // ------------------------------------------------------------------ phone home

    public long heartbeat(String id, Map<String, Object> body) {
        String now = Instant.now().truncatedTo(ChronoUnit.SECONDS).toString();
        Map<String, Object> h = new LinkedHashMap<>(body);
        h.put("id", id);
        h.put("source", "push");
        h.put("last_seen", now);
        h.putIfAbsent("online", true);
        jdbc.update("""
                INSERT INTO host(id, source, json, last_seen) VALUES(?, 'push', ?, ?)
                ON CONFLICT(id) DO UPDATE SET source = 'push', json = excluded.json, last_seen = excluded.last_seen""",
                id, json.writeValueAsString(h), now);
        return bump();
    }

    public long pushEvent(Map<String, Object> body) {
        String now = Instant.now().truncatedTo(ChronoUnit.SECONDS).toString();
        Map<String, Object> e = new LinkedHashMap<>(body);
        e.putIfAbsent("t", now);
        e.put("source", "push");
        String kind = String.valueOf(e.getOrDefault("kind", "note"));
        insertEvent(String.valueOf(e.get("t")), "push", kind, (String) e.get("family"), (String) e.get("host"), e);
        return bump();
    }

    private void insertEvent(String t, String source, String kind, String family, String host, Map<String, Object> e) {
        jdbc.update("INSERT INTO event(t, source, kind, family, host, json) VALUES(?, ?, ?, ?, ?, ?)",
                t, source, kind, family, host, json.writeValueAsString(e));
    }

    private static String sha1(String s) {
        try {
            byte[] d = MessageDigest.getInstance("SHA-1").digest(s.getBytes(StandardCharsets.UTF_8));
            return HexFormat.of().formatHex(d);
        } catch (Exception e) {
            throw new IllegalStateException(e);
        }
    }

    public void logInfo(String msg) {
        log.info(msg);
    }
}
