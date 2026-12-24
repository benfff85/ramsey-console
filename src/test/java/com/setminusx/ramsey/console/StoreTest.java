package com.setminusx.ramsey.console;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DataSourceTransactionManager;
import org.springframework.jdbc.datasource.SingleConnectionDataSource;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import org.springframework.transaction.support.TransactionTemplate;
import tools.jackson.databind.json.JsonMapper;

import java.nio.file.Path;
import java.util.*;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/** Store and API rules on a disposable SQLite database and synthetic snapshots (no collector, no probes). */
class StoreTest {

    @TempDir
    Path dir;

    private Store store;
    private JdbcTemplate jdbc;
    private final JsonMapper json = JsonMapper.builder().build();

    @BeforeEach
    void setUp() {
        SingleConnectionDataSource ds = new SingleConnectionDataSource("jdbc:sqlite:" + dir.resolve("t.db"), true);
        jdbc = new JdbcTemplate(ds);
        store = new Store(jdbc, new TransactionTemplate(new DataSourceTransactionManager(ds)), json);
        store.schema();
    }

    private static Map<String, Object> fam(String name, String status, String cert, Object... kv) {
        Map<String, Object> f = new LinkedHashMap<>();
        f.put("name", name);
        f.put("n", 282);
        f.put("cls", "wave 3");
        f.put("status", status);
        f.put("cert", cert);
        f.put("events", List.of());
        f.put("candidates", List.of());
        for (int i = 0; i < kv.length; i += 2) {
            f.put((String) kv[i], kv[i + 1]);
        }
        return f;
    }

    private static Map<String, Object> snap(String model, List<Map<String, Object>> fams) {
        Map<String, Object> s = new LinkedHashMap<>();
        s.put("generated", "2026-12-21T00:00:00Z");
        if (model != null) {
            s.put("model", model);
        }
        s.put("families", fams);
        s.put("hosts", List.of());
        s.put("history", List.of());
        return s;
    }

    private List<String> eventKinds() {
        return jdbc.queryForList("SELECT kind FROM event ORDER BY id", String.class);
    }

    @Test
    void relabellingToSolvedLogsOneEventNotOnePerFamily() {
        List<Map<String, Object>> before = new ArrayList<>();
        List<Map<String, Object>> after = new ArrayList<>();
        for (int i = 0; i < 72; i++) {
            before.add(fam("s" + i, "closed", "sample"));
            after.add(fam("s" + i, "solved", "sample"));
        }
        store.ingest(snap(null, before));          // the old collector: no model
        store.ingest(snap("2", after));
        assertThat(eventKinds()).containsExactly("bulk");
        assertThat(store.meta(Store.MODEL_KEY)).isEqualTo("2");
        // later, an ordinary change under the same model is logged per family again
        after.set(0, fam("s0", "closed", "full"));
        store.ingest(snap("2", after));
        assertThat(eventKinds()).containsExactly("bulk", "status");
    }

    @Test
    void aStatusChangeNamesTheMachineThatMadeIt() {
        // the last finished step was the M4's pass; then the M1 starts, then a GB10 claims it in a batch
        List<Map<String, Object>> done = List.of(Map.of("kind", "pass1200", "host", "m4", "t", "2026-12-20T13:46:36Z"));
        store.ingest(snap("2", List.of(fam("f", "tried", "none", "events", done, "running", List.of()))));
        store.ingest(snap("2", List.of(fam("f", "running", "none", "events", done, "running", List.of("m1")))));
        store.ingest(snap("2", List.of(fam("f", "queued", "none", "events", done, "running", List.of(),
                "claimed", List.of("gb10-7")))));
        store.ingest(snap("2", List.of(fam("f", "tried", "none", "events", done, "running", List.of()))));
        assertThat(jdbc.queryForList("SELECT json_extract(json, '$.host') FROM event WHERE kind = 'status' ORDER BY id",
                String.class)).containsExactly("m1", "gb10-7", "m4");
    }

    @Test
    void aParkedTreeIsLoggedOnTheMachineHoldingIt() {
        // the M1's tree is older than the M4's latest pass; parking is still the M1's
        List<Map<String, Object>> ev = List.of(
                Map.of("kind", "tree", "host", "m1", "t", "2026-12-18T17:44:25Z"),
                Map.of("kind", "pass3600", "host", "m4", "t", "2026-12-20T19:04:08Z"));
        store.ingest(snap("2", List.of(fam("p", "tried", "none", "events", ev))));
        store.ingest(snap("2", List.of(fam("p", "parked", "none", "events", ev))));
        assertThat(jdbc.queryForObject("SELECT json_extract(json, '$.host') FROM event WHERE kind = 'status'",
                String.class)).isEqualTo("m1");
    }

    @Test
    void eachCandidateIsLoggedOnceEvenOnTheFirstIngest() {
        Map<String, Object> c = Map.of("t", "2026-12-21T01:00:00Z", "host", "m4", "source", "results/x/ZERO-3.txt");
        List<Map<String, Object>> fams = List.of(fam("z", "zero", "full", "candidates", List.of(c),
                "conflict", "also closed (full): proof checked"));
        store.ingest(snap("2", fams));
        store.ingest(snap("2", fams));
        assertThat(eventKinds()).containsExactly("candidate");
        String e = jdbc.queryForObject("SELECT json FROM event", String.class);
        assertThat(e).contains("independent verification required").contains("also closed");
        // a second source for the same family is a second discovery
        Map<String, Object> c2 = Map.of("t", "2026-12-21T02:00:00Z", "host", "gb10-1", "source", "results/y/results.jsonl");
        store.ingest(snap("2", List.of(fam("z", "zero", "full", "candidates", List.of(c, c2)))));
        assertThat(eventKinds()).containsExactly("candidate", "candidate");
        assertThat(store.familyRows().getFirst()).contains("\"candidate\":true");
    }

    @Test
    void missingProjectionIsRepairedWithoutChangingTheVerdict() throws Exception {
        var data = snap("2", List.of(fam("inherited", "closed", "full", "via", "restriction"),
                fam("direct", "closed", "full", "via", "proof")));
        store.ingest(data);
        jdbc.update("UPDATE family SET row_json = json_remove(row_json, '$.via')");
        assertThat(store.ingest(data).changed()).isEqualTo(2);
        assertThat(store.ingest(data).changed()).isZero();
        assertThat(eventKinds()).isEmpty();
        MockMvc mvc = MockMvcBuilders.standaloneSetup(new ApiController(store, new LiveHub(), json)).build();
        mvc.perform(get("/api/families")).andExpect(status().isOk())
                .andExpect(jsonPath("$.rows[?(@.via == 'restriction')].name").value("inherited"))
                .andExpect(jsonPath("$.rows[?(@.via == 'proof')].name").value("direct"));
    }

    @Test
    void rejectsPartialInventoryBeforeAnyWritesEvenIfScreenFillsMissingRows() {
        var a = fam("a", "closed", "full");
        var b = fam("b", "parked", "none");
        var before = snap("2", List.of(a, b));
        before.put("ledger", Map.of("rows", 2));
        store.ingest(before);
        long v = store.version();
        var after = snap("2", List.of(a, b));
        after.put("ledger", Map.of("rows", 1));
        assertThatThrownBy(() -> store.ingest(after)).hasMessageContaining("Incomplete research ledger");
        assertThatThrownBy(() -> store.ingest(snap("2", List.of(a)))).hasMessageContaining("Incomplete family");
        assertThatThrownBy(() -> store.ingest(snap("2", List.of(a, a)))).hasMessageContaining("duplicate");
        assertThat(store.version()).isEqualTo(v);
        assertThat(store.familyRows()).hasSize(2);
        assertThat(eventKinds()).isEmpty();
    }

    @Test
    void failureRefreshesCachedSummaryWithoutOverwritingLastGoodData() throws Exception {
        store.ingest(snap("2", List.of(fam("saved", "closed", "full"))));
        store.collectionStatus(Map.of("ok", true));
        MockMvc mvc = MockMvcBuilders.standaloneSetup(new ApiController(store, new LiveHub(), json)).build();
        mvc.perform(get("/api/summary")).andExpect(jsonPath("$.collector.ok").value(true));
        store.collectionStatus(Map.of("ok", false, "error", "truncated index"));
        mvc.perform(get("/api/summary")).andExpect(jsonPath("$.collector.ok").value(false));
        mvc.perform(get("/api/families")).andExpect(jsonPath("$.rows[0].name").value("saved"));
    }

    @Test
    void listRowDescribesTheSelectedTreeNotTheFirst() {
        Map<String, Object> attempt = Map.of("kind", "tree", "nodes", 272, "closed", 4, "split", 4, "pending", 264,
                "cpu_s", 50000.0, "depth", 2);
        Map<String, Object> certified = Map.of("kind", "tree", "nodes", 16384, "closed", 16384, "split", 0, "pending", 0,
                "cpu_s", 35080.3, "depth", 14, "selected", true);
        store.ingest(snap("2", List.of(fam("d141", "closed", "full", "trees", List.of(attempt, certified)))));
        String row = store.familyRows().getFirst();
        assertThat(row).contains("\"nodes\":16384").contains("\"pending\":0").contains("\"count\":2");
    }

    @Test
    void historyCountsFullSampleAndPendingSeparately() throws Exception {
        store.ingest(snap("2", List.of(
                fam("a", "closed", "full", "closed_t", "2026-12-20T01:00:00Z"),
                fam("b", "solved", "sample", "closed_t", "2026-12-20T02:00:00Z"),
                fam("c", "refuted", "pending", "last_t", "2026-12-20T03:00:00Z"),
                fam("d", "zero", "full", "closed_t", "2026-12-20T04:00:00Z"),
                fam("e", "tried", "none", "last_t", "2026-12-20T05:00:00Z"),
                fam("f", "closed", "full"))));          // no date at all: still counted in the totals
        MockMvc mvc = MockMvcBuilders.standaloneSetup(new ApiController(store, new LiveHub(), json)).build();
        mvc.perform(get("/api/history")).andExpect(status().isOk())
                .andExpect(jsonPath("$.closures[0].day").value("2026-12-20"))
                .andExpect(jsonPath("$.closures[0].full").value(1))
                .andExpect(jsonPath("$.closures[0].sample").value(1))
                .andExpect(jsonPath("$.closures[0].pending").value(1))
                .andExpect(jsonPath("$.totals.full").value(2))
                .andExpect(jsonPath("$.totals.undated").value(1));
    }

    @Test
    void summaryCarriesCandidatesLedgerAndHidesTheHomeFolder() throws Exception {
        Map<String, Object> s = snap("2", List.of(fam("z", "zero", "none")));
        s.put("candidates", List.of(Map.of("family", "z", "source", "results/x/ZERO-3.txt")));
        s.put("ledger", Map.of("generated", "2026-12-21T02:14:48Z", "rows", 1));
        store.ingest(s);
        MockMvc mvc = MockMvcBuilders.standaloneSetup(new ApiController(store, new LiveHub(), json)).build();
        mvc.perform(get("/api/summary")).andExpect(status().isOk())
                .andExpect(jsonPath("$.candidates[0].family").value("z"))
                .andExpect(jsonPath("$.ledger.rows").value(1));
        String home = System.getProperty("user.home");
        assertThat(CollectorService.tail("FileNotFoundError: " + home + "/x/y.tsv")).isEqualTo("FileNotFoundError: ~/x/y.tsv");
    }

    private static Map<String, Object> z1Arm(Object... kv) {
        Map<String, Object> a = new LinkedHashMap<>();
        a.put("state", "paused");
        a.put("stop_reason", "check");
        a.put("current", null);
        a.put("recent", List.of());
        for (int i = 0; i < kv.length; i += 2) {
            a.put((String) kv[i], kv[i + 1]);
        }
        return a;
    }

    /** The plan's synthetic Z1 example: 33,300 solver seconds on 2026-12-22, a2's check pending or verified. */
    private static Map<String, Object> z1Snap(boolean verified, boolean withZ1) {
        Map<String, Object> s = snap("2", List.of(fam("a", "closed", "full", "closed_t", "2026-12-20T01:00:00Z"),
                fam("c", "refuted", "pending", "last_t", "2026-12-20T03:00:00Z")));
        s.put("passes", List.of(Map.of("run", "run1", "cap", 300, "listed", 2, "done", 1)));
        s.put("candidates", List.of(Map.of("family", "c", "source", "results/x/ZERO-1.txt")));
        List<Map<String, Object>> history = new ArrayList<>();
        history.add(Map.of("day", "2026-12-20", "cpu_by_host", Map.of("m4", 100.0), "cpu_by_kind", Map.of("tree", 100.0)));
        if (withZ1) {
            history.add(Map.of("day", "2026-12-22", "cpu_by_host", Map.of("m4", 33300.0),
                    "cpu_by_kind", Map.of("toeplitz", 33300.0)));
            Map<String, Object> z = new LinkedHashMap<>();
            z.put("v", 1);
            z.put("as_of", "2026-12-22T13:00:00Z");
            z.put("stale", false);
            z.put("prefix", z1Arm("min_checked_L", verified ? 260 : null, "next_open_L", verified ? 250 : null,
                    "pending_checks", verified ? 0 : 1, "solver_cpu_s", 33000.0, "check_cpu_s", verified ? 40.0 : 0.0));
            z.put("reach", z1Arm("highest_verified_n", 200, "highest_eligible_n", null, "controls", 1,
                    "solver_cpu_s", 300.0, "check_cpu_s", 0.0));
            s.put("toeplitz", z);
        }
        s.put("history", history);
        return s;
    }

    @Test
    void aVerdictThroughAnotherFamilyCountsOnTheDayItWasAcceptedOnceAndNeverOnItsOwnLastAttempt() throws Exception {
        List<Map<String, Object>> fams = List.of(
                fam("y1_1-1_a1", "closed", "full", "via", "restriction", "last_t", "2026-12-20T01:00:00Z", "closed_t", "2026-12-23T13:49:00Z"),
                fam("y2_1-1_a1", "solved", "sample", "via", "restriction", "last_t", "2026-12-20T01:00:00Z", "closed_t", "2026-12-24T00:04:00Z"),
                fam("y3_1-1_a1", "closed", "full", "via", "restriction", "last_t", "2026-12-20T01:00:00Z"),
                fam("y4_1-1_a1", "closed", "full", "via", "proof", "last_t", "2026-12-19T01:00:00Z"));
        Map<String, Object> s = snap("2", fams);
        s.put("orbit", Map.of("v", 1, "trees", List.of(Map.of("name", "y9_9_a1", "state", "running"))));
        store.ingest(s);
        store.ingest(s);                            // a repeated read adds nothing
        MockMvc mvc = MockMvcBuilders.standaloneSetup(new ApiController(store, new LiveHub(), json)).build();
        mvc.perform(get("/api/history")).andExpect(status().isOk())
                .andExpect(jsonPath("$.closures.length()").value(3))
                .andExpect(jsonPath("$.closures[0].day").value("2026-12-19"))
                .andExpect(jsonPath("$.closures[1].day").value("2026-12-23")).andExpect(jsonPath("$.closures[1].full").value(1))
                .andExpect(jsonPath("$.closures[2].day").value("2026-12-24")).andExpect(jsonPath("$.closures[2].sample").value(1))
                .andExpect(jsonPath("$.totals.full").value(3)).andExpect(jsonPath("$.totals.undated").value(1));
        mvc.perform(get("/api/summary")).andExpect(status().isOk()).andExpect(jsonPath("$.orbit.trees[0].name").value("y9_9_a1"));
        store.ingest(snap("2", fams));              // a collector without the panel clears it
        mvc.perform(get("/api/summary")).andExpect(jsonPath("$.orbit").isEmpty());
    }

    @Test
    void toeplitzSummaryAndHistoryAreIdempotent() throws Exception {
        SingleConnectionDataSource ds = new SingleConnectionDataSource("jdbc:sqlite:" + dir.resolve("base.db"), true);
        JdbcTemplate bj = new JdbcTemplate(ds);
        Store base = new Store(bj, new TransactionTemplate(new DataSourceTransactionManager(ds)), json);
        base.schema();
        base.ingest(z1Snap(false, false));
        base.ingest(z1Snap(false, false));
        base.ingest(z1Snap(false, false));

        store.ingest(z1Snap(false, true));
        store.ingest(z1Snap(false, true));
        MockMvc mvc = MockMvcBuilders.standaloneSetup(new ApiController(store, new LiveHub(), json)).build();
        mvc.perform(get("/api/summary")).andExpect(jsonPath("$.toeplitz.v").value(1))
                .andExpect(jsonPath("$.toeplitz.prefix.pending_checks").value(1))
                .andExpect(jsonPath("$.toeplitz.prefix.min_checked_L").isEmpty());
        store.ingest(z1Snap(true, true));          // a2's check lands: only the bound changes
        mvc.perform(get("/api/summary")).andExpect(status().isOk())
                .andExpect(jsonPath("$.toeplitz.prefix.min_checked_L").value(260))
                .andExpect(jsonPath("$.toeplitz.prefix.next_open_L").value(250))
                .andExpect(jsonPath("$.toeplitz.reach.highest_verified_n").value(200));
        mvc.perform(get("/api/history")).andExpect(status().isOk())
                .andExpect(jsonPath("$.daily.length()").value(2))
                .andExpect(jsonPath("$.daily[1].day").value("2026-12-22"))
                .andExpect(jsonPath("$.daily[1].cpu_by_host.m4").value(33300.0))
                .andExpect(jsonPath("$.daily[1].cpu_by_kind.toeplitz").value(33300.0));

        MockMvc bm = MockMvcBuilders.standaloneSetup(new ApiController(base, new LiveHub(), json)).build();
        String[] same = {"/api/families"};
        for (String path : same) {
            assertThat(mvc.perform(get(path)).andReturn().getResponse().getContentAsString())
                    .isEqualTo(bm.perform(get(path)).andReturn().getResponse().getContentAsString());
        }
        Map<String, Object> zs = json.readValue(mvc.perform(get("/api/summary")).andReturn().getResponse().getContentAsString(), Map.class);
        Map<String, Object> bs = json.readValue(bm.perform(get("/api/summary")).andReturn().getResponse().getContentAsString(), Map.class);
        for (String k : List.of("passes", "candidates", "ledger", "coverage")) {
            assertThat(zs.get(k)).as(k).isEqualTo(bs.get(k));
        }
        Map<String, Object> zh = json.readValue(mvc.perform(get("/api/history")).andReturn().getResponse().getContentAsString(), Map.class);
        Map<String, Object> bh = json.readValue(bm.perform(get("/api/history")).andReturn().getResponse().getContentAsString(), Map.class);
        for (String k : List.of("closures", "totals")) {
            assertThat(zh.get(k)).as(k).isEqualTo(bh.get(k));
        }
        String ev = "SELECT kind || ':' || COALESCE(family, '') FROM event ORDER BY id";
        assertThat(jdbc.queryForList(ev, String.class)).isEqualTo(bj.queryForList(ev, String.class));
        assertThat(jdbc.queryForList("SELECT json FROM snapshot ORDER BY t", String.class))
                .isEqualTo(bj.queryForList("SELECT json FROM snapshot ORDER BY t", String.class));

        store.ingest(z1Snap(true, false));         // an older collector: no Z1 key, the panel goes away
        mvc.perform(get("/api/summary")).andExpect(jsonPath("$.toeplitz").isEmpty());
        ds.destroy();
    }

    private static List<Object> below(String name, int n, int parts, String outcome, boolean recounted) {
        return Arrays.asList(name, n, parts, outcome, 12.5, "waiting".equals(outcome) ? null : "m4",
                "waiting".equals(outcome) ? null : "2026-12-22T04:00:00Z", recounted);
    }

    private Map<String, Object> belowSnap(List<List<Object>> rows) {
        Map<String, Object> s = snap("2", List.of(fam("a", "closed", "full")));
        s.put("below282", Map.of("v", 1, "small", Map.of("listed", rows.size())));
        s.put("below282_rows", rows);
        return s;
    }

    @Test
    void belowFamiliesStayOutOfTheFamilyListAndItsEvents() {
        store.ingest(belowSnap(List.of(below("y1", 200, 40, "waiting", false))));
        store.ingest(belowSnap(List.of(below("y1", 200, 40, "zero", true), below("y2", 281, 150, "timeout", false))));
        assertThat(store.familyRows()).hasSize(1);
        assertThat(eventKinds()).doesNotContain("status", "candidate");
        assertThat(jdbc.queryForObject("SELECT outcome FROM below282 WHERE name = 'y1'", String.class)).isEqualTo("zero");
        assertThat(store.meta("below282")).contains("\"listed\":2");
    }

    @Test
    void aSnapshotWithoutTheTestKeepsWhatWasSeen() {
        store.ingest(belowSnap(List.of(below("y1", 200, 40, "zero", true))));
        store.ingest(snap("2", List.of(fam("a", "closed", "full"))));
        assertThat(jdbc.queryForObject("SELECT count(*) FROM below282", Integer.class)).isEqualTo(1);
        assertThat(store.meta("below282")).contains("listed");
    }

    @Test
    void theBelowListFiltersSortsAndPages() throws Exception {
        store.ingest(belowSnap(List.of(below("y_a", 200, 40, "zero", true), below("y_b", 230, 90, "zero", false),
                below("y_c", 281, 150, "timeout", false), below("y_d", 281, 60, "none", false), below("y%e", 210, 70, "waiting", false))));
        MockMvc mvc = MockMvcBuilders.standaloneSetup(new ApiController(store, new LiveHub(), json)).build();
        mvc.perform(get("/api/below282?outcome=zero")).andExpect(status().isOk()).andExpect(jsonPath("$.total").value(2))
                .andExpect(jsonPath("$.rows[0].name").value("y_b")).andExpect(jsonPath("$.rows[0].n").value(230))
                .andExpect(jsonPath("$.rows[1].recounted").value(true));
        mvc.perform(get("/api/below282?size=large")).andExpect(jsonPath("$.total").value(1)).andExpect(jsonPath("$.rows[0].name").value("y_c"));
        mvc.perform(get("/api/below282?nmin=205&nmax=230")).andExpect(jsonPath("$.total").value(2));
        mvc.perform(get("/api/below282").param("q", "%e")).andExpect(jsonPath("$.total").value(1)).andExpect(jsonPath("$.rows[0].name").value("y%e"));
        mvc.perform(get("/api/below282?q=_a")).andExpect(jsonPath("$.total").value(1));
        mvc.perform(get("/api/below282?sort=parts&offset=1&limit=2")).andExpect(jsonPath("$.total").value(5))
                .andExpect(jsonPath("$.rows.length()").value(2)).andExpect(jsonPath("$.rows[0].name").value("y_b"));
        mvc.perform(get("/api/below282?sort=n;DROP&limit=99999")).andExpect(status().isOk()).andExpect(jsonPath("$.rows.length()").value(5));
        mvc.perform(get("/api/summary")).andExpect(jsonPath("$.below282.v").value(1));
    }
}
