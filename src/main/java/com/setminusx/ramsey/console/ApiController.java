package com.setminusx.ramsey.console;

import org.springframework.http.CacheControl;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.context.request.WebRequest;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;
import tools.jackson.databind.json.JsonMapper;

import jakarta.servlet.http.HttpServletResponse;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.*;
import java.util.concurrent.ConcurrentHashMap;

/**
 * Read-only API. Every response is built from the store and cached until the data version moves, with the version
 * as its ETag, so a page polling or reconnecting costs a 304.
 */
@RestController
@RequestMapping("/api")
public class ApiController {

    private static final long STALE_S = 15 * 60;

    private final Store store;
    private final LiveHub live;
    private final JsonMapper json;
    private final Map<String, CachedBody> cache = new ConcurrentHashMap<>();

    private record CachedBody(long version, String body) {
    }

    public ApiController(Store store, LiveHub live, JsonMapper json) {
        this.store = store;
        this.live = live;
        this.json = json;
    }

    private ResponseEntity<String> cached(WebRequest req, String key, java.util.function.Supplier<String> build) {
        long v = store.version();
        String etag = "W/\"" + v + "\"";     // weak: Tomcat will not gzip a response with a strong ETag
        if (req.checkNotModified(etag)) {
            return null;
        }
        CachedBody c = cache.get(key);
        if (c == null || c.version() != v) {
            c = new CachedBody(v, build.get());
            cache.put(key, c);
        }
        return ResponseEntity.ok().eTag(etag).cacheControl(CacheControl.noCache())
                .contentType(MediaType.APPLICATION_JSON).body(c.body());
    }

    @GetMapping("/families")
    public ResponseEntity<String> families(WebRequest req) {
        return cached(req, "families", () -> "{\"version\":" + store.version() + ",\"rows\":["
                + String.join(",", store.familyRows()) + "]}");
    }

    @GetMapping("/families/{name}")
    public ResponseEntity<String> family(@PathVariable String name, WebRequest req) {
        if (!name.matches("[A-Za-z0-9_.-]{1,80}")) {
            return ResponseEntity.badRequest().build();
        }
        String d = store.familyDetail(name);
        if (d == null) {
            return ResponseEntity.notFound().build();
        }
        return cached(req, "family:" + name, () -> "{\"family\":" + store.familyDetail(name) + ",\"pushed\":["
                + String.join(",", store.events(100, name)) + "]}");
    }

    @GetMapping("/summary")
    public ResponseEntity<String> summary(WebRequest req) {
        return cached(req, "summary", this::buildSummary);
    }

    /** The below-282 test's families. The server pages them (~64,000 rows); not cached, since the filters are free text. */
    @GetMapping("/below282")
    public ResponseEntity<String> below(@RequestParam(required = false) String outcome, @RequestParam(required = false) String size,
                                        @RequestParam(required = false) Integer nmin, @RequestParam(required = false) Integer nmax,
                                        @RequestParam(required = false) String q, @RequestParam(required = false) String sort,
                                        @RequestParam(defaultValue = "0") int offset, @RequestParam(defaultValue = "100") int limit) {
        return ResponseEntity.ok().cacheControl(CacheControl.noCache()).contentType(MediaType.APPLICATION_JSON)
                .body(json.writeValueAsString(store.below(outcome, size, nmin, nmax, q, sort, Math.max(0, offset),
                        Math.max(1, Math.min(limit, 500)))));
    }

    @GetMapping("/history")
    public ResponseEntity<String> history(WebRequest req) {
        return cached(req, "history", this::buildHistory);
    }

    @GetMapping("/events")
    public ResponseEntity<String> events(@RequestParam(defaultValue = "60") int limit, WebRequest req) {
        int lim = Math.max(1, Math.min(limit, 500));
        return cached(req, "events:" + lim, () -> "[" + String.join(",", store.events(lim, null)) + "]");
    }

    @GetMapping(path = "/stream", produces = MediaType.TEXT_EVENT_STREAM_VALUE)
    public SseEmitter stream(HttpServletResponse resp) {
        resp.setHeader("X-Accel-Buffering", "no");     // nginx: pass events straight through
        resp.setHeader("Cache-Control", "no-cache");
        return live.subscribe(store.version());
    }

    @GetMapping("/health")
    public Map<String, Object> health() {
        return Map.of("ok", true, "version", store.version());
    }

    // ------------------------------------------------------------------ builders

    @SuppressWarnings("unchecked")
    private String buildSummary() {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("version", store.version());
        out.put("generated", store.meta("generated"));
        out.put("collector", parse(store.meta("collector"), Map.of()));
        out.put("vast", parse(store.meta("vast"), Map.of()));
        out.put("passes", parse(store.meta("passes"), List.of()));
        out.put("toeplitz", parse(store.meta("toeplitz"), Map.of()));
        out.put("orbit", parse(store.meta("orbit"), Map.of()));
        out.put("below282", parse(store.meta("below282"), Map.of()));
        out.put("candidates", parse(store.meta("candidates"), List.of()));
        out.put("ledger", parse(store.meta("ledger"), Map.of()));
        out.put("warnings", parse(store.meta("warnings"), List.of()));
        out.put("coverage", parse(store.meta("coverage"), Map.of()));
        out.put("hosts", hosts());
        List<Object> ev = new ArrayList<>();
        for (String e : store.events(40, null)) {
            ev.add(parse(e, Map.of()));
        }
        out.put("events", ev);
        return json.writeValueAsString(out);
    }

    @SuppressWarnings("unchecked")
    private List<Map<String, Object>> hosts() {
        List<Map<String, Object>> out = new ArrayList<>();
        Instant now = Instant.now();
        for (Map<String, Object> r : store.hostRows()) {
            Map<String, Object> h = (Map<String, Object>) parse((String) r.get("json"), new LinkedHashMap<>());
            h.put("source", r.get("source"));
            Instant seen = Instant.parse((String) r.get("last_seen"));
            h.put("last_seen", r.get("last_seen"));
            long age = now.getEpochSecond() - seen.getEpochSecond();
            h.put("age_s", age);
            if (age > STALE_S && !"ended".equals(h.get("phase"))) {
                h.put("online", false);
                h.put("stale", true);
            }
            out.add(h);
        }
        out.sort(Comparator.comparingInt((Map<String, Object> h) -> switch (String.valueOf(h.get("kind"))) {
            case "home" -> "m4".equals(h.get("id")) ? 0 : 1;
            case "vast" -> 2;
            default -> 3;
        }).thenComparing(h -> Boolean.TRUE.equals(h.get("online")) ? 0 : 1).thenComparing(h -> String.valueOf(h.get("id"))));
        return out;
    }

    @SuppressWarnings("unchecked")
    private String buildHistory() {
        Map<String, Object> out = new LinkedHashMap<>();
        List<Object> daily = new ArrayList<>();
        for (String d : store.daily()) {
            daily.add(parse(d, Map.of()));
        }
        out.put("daily", daily);
        // families closed or solved per day, by the certificate each holds today: full (closed), sample (solved on a
        // 5% check) and pending (refuted, check not done); with no recorded closing time the last-worked time stands
        // in, except for a family settled through another one, which then counts as undated
        Map<String, Map<String, Integer>> byDay = new TreeMap<>();
        Map<String, Integer> totals = new LinkedHashMap<>(Map.of("full", 0, "sample", 0, "pending", 0, "undated", 0));
        for (Map<String, Object> r : store.closureRows()) {
            Map<String, Object> row = (Map<String, Object>) parse((String) r.get("row_json"), Map.of());
            String cert = switch (String.valueOf(r.get("status"))) {
                case "closed" -> "full";
                case "solved" -> "sample";
                default -> "pending";
            };
            totals.merge(cert, 1, Integer::sum);
            Object t = row.get("closed_t") instanceof String ct && ct.length() >= 10 ? ct : row.get("last_t");
            if ("restriction".equals(row.get("via")) && !(row.get("closed_t") instanceof String)) {
                t = null;       // its own last attempt says nothing about when another family's proof settled it
            }
            if (!(t instanceof String s) || s.length() < 10) {
                totals.merge("undated", 1, Integer::sum);
                continue;
            }
            byDay.computeIfAbsent(s.substring(0, 10), k -> new TreeMap<>()).merge(cert, 1, Integer::sum);
        }
        List<Map<String, Object>> closures = new ArrayList<>();
        byDay.forEach((day, c) -> {
            Map<String, Object> m = new LinkedHashMap<>();
            m.put("day", day);
            m.putAll(c);
            closures.add(m);
        });
        out.put("closures", closures);
        out.put("totals", totals);       // every closed, solved and refuted family, dated or not: matches the Overview
        // count snapshots, thinned to one an hour for the last 30 days
        String since = Instant.now().minus(30, ChronoUnit.DAYS).toString();
        List<Object> snaps = new ArrayList<>();
        String lastHour = "";
        for (Map<String, Object> s : store.snapshots(since)) {
            String t = (String) s.get("t");
            String hour = t.substring(0, 13);
            if (hour.equals(lastHour)) {
                continue;
            }
            lastHour = hour;
            Map<String, Object> m = new LinkedHashMap<>();
            m.put("t", t);
            m.putAll((Map<String, Object>) parse((String) s.get("json"), Map.of()));
            snaps.add(m);
        }
        out.put("snapshots", snaps);
        return json.writeValueAsString(out);
    }

    private Object parse(String s, Object fallback) {
        if (s == null) {
            return fallback;
        }
        try {
            return json.readValue(s, Object.class);
        } catch (RuntimeException e) {
            return fallback;
        }
    }
}
