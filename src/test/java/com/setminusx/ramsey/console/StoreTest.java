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
}
