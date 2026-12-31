package com.fintech.regime.flink;

import java.io.Serializable;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.time.LocalDate;
import java.util.ArrayList;
import java.util.Base64;
import java.util.List;

import org.apache.flink.api.common.eventtime.WatermarkStrategy;
import org.apache.flink.api.common.functions.FlatMapFunction;
import org.apache.flink.api.common.state.ListState;
import org.apache.flink.api.common.state.ListStateDescriptor;
import org.apache.flink.api.common.typeinfo.Types;
import org.apache.flink.api.java.utils.ParameterTool;
import org.apache.flink.configuration.Configuration;
import org.apache.flink.connector.kafka.source.KafkaSource;
import org.apache.flink.connector.kafka.source.enumerator.initializer.OffsetsInitializer;
import org.apache.flink.streaming.api.CheckpointingMode;
import org.apache.flink.streaming.api.datastream.DataStream;
import org.apache.flink.streaming.api.environment.StreamExecutionEnvironment;
import org.apache.flink.streaming.api.functions.KeyedProcessFunction;
import org.apache.flink.streaming.api.functions.ProcessFunction;
import org.apache.flink.streaming.api.functions.sink.DiscardingSink;
import org.apache.flink.util.Collector;

import org.apache.flink.shaded.jackson2.com.fasterxml.jackson.databind.JsonNode;
import org.apache.flink.shaded.jackson2.com.fasterxml.jackson.databind.ObjectMapper;
import org.apache.flink.shaded.jackson2.com.fasterxml.jackson.databind.node.ObjectNode;

import org.apache.flink.api.common.serialization.SimpleStringSchema;

/**
 * 日频特征作业：每来一根日 K，按标的滚动更新行情，产出与批处理相同的单标的列。
 *
 * 赛题写的「窗口聚合 1 天」在这里是事件粒度：一根日 K 就是一个交易日。
 * 更长窗口放在按标的保存的滚动状态里，最多保留 61 根，并由检查点带走。
 * 窗口还不够、或最高最低成交额缺失时，对应列写出 JSON null，不把缺失记成 0。
 *
 * 横截面离散、与市场相关、宏观和陈旧度依赖全市场与公布时点，仍由批处理宽表计算。
 * 写入 dws.daily_features_flink，不覆盖批处理宽表。
 * ClickHouse HTTP 写入是至少一次。重复行由 ReplacingMergeTree 按计算时间留最新。
 * 从最新位移开始读。更早的测试消息不会插到回放历史前面。比状态里最后一天更早的消息直接丢掉。
 */
public final class DailyFeatureJob {

    private static final ObjectMapper MAPPER = new ObjectMapper();
    /** 60 日收益需要 61 个收盘。 */
    private static final int KEEP = 61;
    static final String FEATURE_VERSION = "flink-1d-v2";

    public static void main(String[] args) throws Exception {
        ParameterTool params = ParameterTool.fromArgs(args);
        final int parallelism = params.getInt("parallelism", 2);
        final int batchSize = params.getInt("batch-size", 200);
        final long flushIntervalMs = params.getLong("flush-interval-ms", 5_000L);
        final String kafkaBootstrap = envOr("KAFKA_BOOTSTRAP", "kafka:9092");
        final String topic = envOr("TOPIC_IN", "market.bar.raw");
        final String groupId = envOr("KAFKA_GROUP", "regime-flink-daily-feature-v2");
        final String chHost = envOr("CLICKHOUSE_HOST", "clickhouse");
        final int chPort = Integer.parseInt(envOr("CLICKHOUSE_PORT", "8123"));
        final String chUser = envOr("CLICKHOUSE_USER", "regime");

        StreamExecutionEnvironment env = StreamExecutionEnvironment.getExecutionEnvironment();
        env.setParallelism(parallelism);
        env.enableCheckpointing(30_000L);
        env.getCheckpointConfig().setCheckpointingMode(CheckpointingMode.AT_LEAST_ONCE);
        env.getCheckpointConfig().setMinPauseBetweenCheckpoints(5_000L);
        env.getCheckpointConfig().setTolerableCheckpointFailureNumber(3);

        KafkaSource<String> source = KafkaSource.<String>builder()
                .setBootstrapServers(kafkaBootstrap)
                .setTopics(topic)
                .setGroupId(groupId)
                .setStartingOffsets(OffsetsInitializer.latest())
                .setValueOnlyDeserializer(new SimpleStringSchema())
                .setProperty("partition.discovery.interval.ms", "60000")
                .build();

        DataStream<String> bars = env
                .fromSource(source, WatermarkStrategy.noWatermarks(), "kafka-source")
                .uid("feature-kafka-source")
                .flatMap(new ParseBar())
                .name("parse-bar")
                .uid("parse-bar");

        bars.keyBy(row -> row.substring(0, row.indexOf('|')))
                .process(new RollingDaily())
                .name("roll-1d")
                .uid("roll-1d")
                .keyBy(row -> 0)
                .process(new ClickHouseBatchSink(
                        new ClickHouseClient(chHost, chPort, chUser),
                        batchSize, flushIntervalMs))
                .name("ch-insert-daily-feature")
                .uid("ch-daily-feature")
                .addSink(new DiscardingSink<>())
                .name("discard-daily-feature");

        env.execute("regime-daily-feature");
    }

    /** 合法行情变成 symbol|day|close|high|low|amount。脏数据直接丢掉。 */
    static final class ParseBar implements FlatMapFunction<String, String> {
        private static final long serialVersionUID = 1L;

        @Override
        public void flatMap(String raw, Collector<String> out) {
            try {
                JsonNode n = MAPPER.readTree(raw);
                if (n == null || !n.isObject()) {
                    return;
                }
                String symbol = n.path("symbol").asText("");
                String day = n.path("trade_date").asText("");
                if (symbol.isEmpty() || day.length() != 10 || !n.hasNonNull("close")) {
                    return;
                }
                LocalDate.parse(day);
                double close = n.get("close").asDouble();
                if (!(close > 0) || Double.isNaN(close)) {
                    return;
                }
                double high = optional(n, "high");
                double low = optional(n, "low");
                double amount = optional(n, "amount");
                out.collect(symbol + "|" + day + "|" + num(close) + "|" + num(high) + "|"
                        + num(low) + "|" + num(amount));
            } catch (Exception ignored) {
                // 单条脏数据不让作业失败。格式问题留给行情入库作业的死信表。
            }
        }
    }

    static final class RollingDaily extends KeyedProcessFunction<String, String, String> {
        private static final long serialVersionUID = 1L;
        private transient ListState<String> history;

        @Override
        public void open(Configuration parameters) {
            history = getRuntimeContext().getListState(
                    new ListStateDescriptor<>("ohlc", Types.STRING));
        }

        @Override
        public void processElement(String row, Context ctx, Collector<String> out) throws Exception {
            int p1 = row.indexOf('|');
            String symbol = row.substring(0, p1);
            String packed = row.substring(p1 + 1);
            String day = packed.substring(0, 10);

            ArrayList<String> kept = new ArrayList<>();
            for (String item : history.get()) {
                kept.add(item);
            }
            if (!kept.isEmpty()) {
                String lastDay = kept.get(kept.size() - 1).substring(0, 10);
                int cmp = day.compareTo(lastDay);
                if (cmp < 0) {
                    return;
                }
                if (cmp == 0) {
                    kept.set(kept.size() - 1, packed);
                } else {
                    kept.add(packed);
                }
            } else {
                kept.add(packed);
            }
            if (kept.size() > KEEP) {
                kept.subList(0, kept.size() - KEEP).clear();
            }
            history.update(kept);

            double[] closes = new double[kept.size()];
            double[] highs = new double[kept.size()];
            double[] lows = new double[kept.size()];
            double[] amounts = new double[kept.size()];
            for (int i = 0; i < kept.size(); i++) {
                String[] parts = kept.get(i).split("\\|", -1);
                closes[i] = Double.parseDouble(parts[1]);
                highs[i] = parseOrNan(parts, 2);
                lows[i] = parseOrNan(parts, 3);
                amounts[i] = parseOrNan(parts, 4);
            }
            out.collect(toJson(symbol, day, closes, highs, lows, amounts));
        }
    }

    static String toJson(String symbol, String day, double[] closes, double[] highs,
                          double[] lows, double[] amounts) throws Exception {
        ObjectNode row = MAPPER.createObjectNode();
        row.put("symbol", symbol);
        row.put("trade_date", day);
        row.put("feature_version", FEATURE_VERSION);
        put(row, "ret_1d", ret(closes, 1));
        put(row, "ret_5d", ret(closes, 5));
        put(row, "vol_20d", vol(closes, 20));
        put(row, "vol_60d", vol(closes, 60));
        put(row, "skew_20d", skew(closes, 20));
        put(row, "kurt_20d", kurt(closes, 20));
        put(row, "amplitude_1d", amplitude(closes, highs, lows));
        put(row, "mom_20d", ret(closes, 20));
        put(row, "mom_60d", ret(closes, 60));
        put(row, "reversal_5d", negate(ret(closes, 5)));
        put(row, "ma_dev_20", maDev(closes, 20));
        put(row, "ma_dev_60", maDev(closes, 60));
        put(row, "breakout_20", breakout(closes, 20));
        put(row, "trend_slope_20", slope(closes, 20));
        put(row, "downside_vol_20d", downsideVol(closes, 20));
        put(row, "max_drawdown_60d", maxDrawdown(closes, 60));
        put(row, "liquidity_20d", liquidity(closes, amounts, 20));
        return MAPPER.writeValueAsString(row);
    }

    private static void put(ObjectNode row, String name, double value) {
        if (Double.isNaN(value)) {
            row.putNull(name);
        } else {
            row.put(name, value);
        }
    }

    static double ret(double[] closes, int n) {
        if (closes.length <= n) {
            return Double.NaN;
        }
        double prev = closes[closes.length - 1 - n];
        double last = closes[closes.length - 1];
        if (!(prev > 0) || !finite(last)) {
            return Double.NaN;
        }
        return last / prev - 1.0;
    }

    static double vol(double[] closes, int window) {
        double[] rets = lastReturns(closes, window);
        if (rets == null) {
            return Double.NaN;
        }
        return sampleStd(rets) * Math.sqrt(252.0);
    }

    static double downsideVol(double[] closes, int window) {
        double[] rets = lastReturns(closes, window);
        if (rets == null) {
            return Double.NaN;
        }
        for (int i = 0; i < rets.length; i++) {
            if (rets[i] > 0) {
                rets[i] = 0;
            }
        }
        return sampleStd(rets) * Math.sqrt(252.0);
    }

    /** 与 pandas rolling.skew 一致：调整后的 Fisher-Pearson G1。 */
    static double skew(double[] closes, int window) {
        double[] rets = lastReturns(closes, window);
        if (rets == null || rets.length < 3) {
            return Double.NaN;
        }
        int n = rets.length;
        double mean = mean(rets);
        double m2 = 0;
        double m3 = 0;
        for (double v : rets) {
            double d = v - mean;
            double d2 = d * d;
            m2 += d2;
            m3 += d2 * d;
        }
        m2 = zeroFperr(m2);
        m3 = zeroFperr(m3);
        if (m2 == 0) {
            return 0;
        }
        return (n * Math.sqrt(n - 1) / (n - 2)) * (m3 / Math.pow(m2, 1.5));
    }

    /** 与 pandas rolling.kurt 一致：超额峰度，正态为 0。 */
    static double kurt(double[] closes, int window) {
        double[] rets = lastReturns(closes, window);
        if (rets == null || rets.length < 4) {
            return Double.NaN;
        }
        int n = rets.length;
        double mean = mean(rets);
        double m2 = 0;
        double m4 = 0;
        for (double v : rets) {
            double d = v - mean;
            double d2 = d * d;
            m2 += d2;
            m4 += d2 * d2;
        }
        double adj = 3.0 * (n - 1) * (n - 1) / ((n - 2.0) * (n - 3));
        double numerator = zeroFperr(n * (n + 1.0) * (n - 1) * m4);
        double denominator = zeroFperr((n - 2.0) * (n - 3) * m2 * m2);
        if (denominator == 0) {
            return 0;
        }
        return numerator / denominator - adj;
    }

    static double maDev(double[] closes, int window) {
        if (closes.length < window) {
            return Double.NaN;
        }
        double sum = 0;
        for (int i = closes.length - window; i < closes.length; i++) {
            if (!finite(closes[i])) {
                return Double.NaN;
            }
            sum += closes[i];
        }
        double ma = sum / window;
        if (!(ma > 0)) {
            return Double.NaN;
        }
        return closes[closes.length - 1] / ma - 1.0;
    }

    static double breakout(double[] closes, int window) {
        if (closes.length <= window) {
            return Double.NaN;
        }
        int from = closes.length - 1 - window;
        int to = closes.length - 1;
        double prior = Double.NEGATIVE_INFINITY;
        for (int i = from; i < to; i++) {
            if (!finite(closes[i])) {
                return Double.NaN;
            }
            if (closes[i] > prior) {
                prior = closes[i];
            }
        }
        return closes[closes.length - 1] > prior ? 1.0 : 0.0;
    }

    static double slope(double[] closes, int window) {
        if (closes.length < window) {
            return Double.NaN;
        }
        int from = closes.length - window;
        double mean = 0;
        for (int i = 0; i < window; i++) {
            if (!finite(closes[from + i])) {
                return Double.NaN;
            }
            mean += closes[from + i];
        }
        mean /= window;
        double xMean = (window - 1) / 2.0;
        double var = 0;
        double cov = 0;
        for (int i = 0; i < window; i++) {
            double x = i - xMean;
            var += x * x;
            cov += x * (closes[from + i] - mean);
        }
        if (!(var > 0)) {
            return Double.NaN;
        }
        return cov / var;
    }

    static double maxDrawdown(double[] closes, int window) {
        if (closes.length < window) {
            return Double.NaN;
        }
        double peak = Double.NEGATIVE_INFINITY;
        for (int i = closes.length - window; i < closes.length; i++) {
            if (!finite(closes[i])) {
                return Double.NaN;
            }
            if (closes[i] > peak) {
                peak = closes[i];
            }
        }
        if (!(peak > 0)) {
            return Double.NaN;
        }
        return (peak - closes[closes.length - 1]) / peak;
    }

    static double amplitude(double[] closes, double[] highs, double[] lows) {
        if (closes.length < 2) {
            return Double.NaN;
        }
        int i = closes.length - 1;
        double prev = closes[i - 1];
        if (!(prev > 0) || !finite(highs[i]) || !finite(lows[i])) {
            return Double.NaN;
        }
        return (highs[i] - lows[i]) / prev;
    }

    static double liquidity(double[] closes, double[] amounts, int window) {
        if (closes.length <= window) {
            return Double.NaN;
        }
        int end = closes.length - 1;
        double sum = 0;
        for (int i = 0; i < window; i++) {
            int idx = end - window + 1 + i;
            double prev = closes[idx - 1];
            double amt = amounts[idx];
            if (!(prev > 0) || !finite(closes[idx]) || !finite(amt) || !(amt > 0)) {
                return Double.NaN;
            }
            sum += Math.abs(closes[idx] / prev - 1.0) / amt;
        }
        return sum / window;
    }

    static double sampleStd(double[] x) {
        if (x.length < 2) {
            return Double.NaN;
        }
        double mean = mean(x);
        double ss = 0;
        for (double v : x) {
            double d = v - mean;
            ss += d * d;
        }
        return Math.sqrt(ss / (x.length - 1));
    }

    /** 最近 window 个收益。样本不够或中间有空值时返回 null。 */
    static double[] lastReturns(double[] closes, int window) {
        if (closes.length <= window) {
            return null;
        }
        double[] rets = new double[window];
        int end = closes.length - 1;
        for (int i = 0; i < window; i++) {
            int idx = end - window + 1 + i;
            double prev = closes[idx - 1];
            if (!(prev > 0) || !finite(closes[idx])) {
                return null;
            }
            rets[i] = closes[idx] / prev - 1.0;
        }
        return rets;
    }

    private static double mean(double[] x) {
        double s = 0;
        for (double v : x) {
            s += v;
        }
        return s / x.length;
    }

    private static double negate(double v) {
        return Double.isNaN(v) ? Double.NaN : -v;
    }

    private static double zeroFperr(double v) {
        return Math.abs(v) < 1e-14 ? 0 : v;
    }

    private static boolean finite(double v) {
        return !Double.isNaN(v) && !Double.isInfinite(v);
    }

    private static double optional(JsonNode n, String name) {
        if (n.hasNonNull(name) && n.get(name).isNumber()) {
            return n.get(name).asDouble();
        }
        return Double.NaN;
    }

    private static String num(double v) {
        return finite(v) ? Double.toString(v) : "";
    }

    private static double parseOrNan(String[] parts, int index) {
        if (index >= parts.length || parts[index].isEmpty()) {
            return Double.NaN;
        }
        return Double.parseDouble(parts[index]);
    }

    private static String envOr(String key, String fallback) {
        String v = System.getenv(key);
        return (v == null || v.isEmpty()) ? fallback : v;
    }

    private static final class ClickHouseBatchSink extends ProcessFunction<String, String> {
        private static final long serialVersionUID = 1L;
        private final ClickHouseClient client;
        private final int batchSize;
        private final long flushIntervalMs;
        private transient ArrayList<String> buffer;
        private transient long pendingTimer;

        ClickHouseBatchSink(ClickHouseClient client, int batchSize, long flushIntervalMs) {
            this.client = client;
            this.batchSize = batchSize;
            this.flushIntervalMs = flushIntervalMs;
        }

        @Override
        public void open(Configuration parameters) throws Exception {
            buffer = new ArrayList<>(batchSize);
            client.init();
            client.ping();
        }

        @Override
        public void processElement(String row, Context ctx, Collector<String> out) {
            buffer.add(row);
            if (buffer.size() >= batchSize) {
                flush();
            } else {
                arm(ctx);
            }
        }

        @Override
        public void onTimer(long timestamp, OnTimerContext ctx, Collector<String> out) {
            flush();
            pendingTimer = 0L;
            arm(ctx);
        }

        private void arm(Context ctx) {
            long now = ctx.timerService().currentProcessingTime();
            if (pendingTimer == 0L || pendingTimer <= now) {
                pendingTimer = now + flushIntervalMs;
                ctx.timerService().registerProcessingTimeTimer(pendingTimer);
            }
        }

        private void flush() {
            if (buffer.isEmpty()) {
                return;
            }
            try {
                client.insert(buffer);
            } catch (Exception e) {
                throw new RuntimeException("写 dws.daily_features_flink 失败，本批将由 Kafka 重放", e);
            } finally {
                buffer.clear();
            }
        }
    }

    private static final class ClickHouseClient implements Serializable {
        private static final long serialVersionUID = 1L;
        private final String host;
        private final int port;
        private final String user;
        private transient HttpClient http;
        private transient String authHeader;

        ClickHouseClient(String host, int port, String user) {
            this.host = host;
            this.port = port;
            this.user = user;
        }

        void init() {
            String password = System.getenv("CLICKHOUSE_PASSWORD");
            if (password == null || password.isEmpty()) {
                throw new IllegalStateException("环境变量 CLICKHOUSE_PASSWORD 未设置");
            }
            authHeader = "Basic " + Base64.getEncoder()
                    .encodeToString((user + ":" + password).getBytes(StandardCharsets.UTF_8));
            http = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(10)).build();
        }

        void ping() throws Exception {
            HttpRequest req = request("SELECT 1").timeout(Duration.ofSeconds(10)).GET().build();
            HttpResponse<String> resp = http.send(req, HttpResponse.BodyHandlers.ofString());
            if (resp.statusCode() != 200) {
                throw new IllegalStateException("ClickHouse 连通性检查失败: HTTP " + resp.statusCode());
            }
        }

        void insert(List<String> rows) throws Exception {
            String sql = "INSERT INTO dws.daily_features_flink "
                    + "(trade_date, symbol, ret_1d, ret_5d, vol_20d, vol_60d, skew_20d, kurt_20d, "
                    + "amplitude_1d, mom_20d, mom_60d, reversal_5d, ma_dev_20, ma_dev_60, "
                    + "breakout_20, trend_slope_20, downside_vol_20d, max_drawdown_60d, "
                    + "liquidity_20d, feature_version) "
                    + "FORMAT JSONEachRow";
            HttpRequest req = request(sql, "date_time_input_format=best_effort")
                    .header("Content-Type", "application/x-ndjson")
                    .timeout(Duration.ofSeconds(30))
                    .POST(HttpRequest.BodyPublishers.ofString(String.join("\n", rows), StandardCharsets.UTF_8))
                    .build();
            HttpResponse<String> resp = http.send(req, HttpResponse.BodyHandlers.ofString());
            if (resp.statusCode() != 200) {
                throw new IllegalStateException("ClickHouse HTTP " + resp.statusCode() + ": " + resp.body());
            }
        }

        private HttpRequest.Builder request(String queryText, String... settings) {
            StringBuilder url = new StringBuilder("http://")
                    .append(host).append(':').append(port).append("/?query=")
                    .append(URLEncoder.encode(queryText, StandardCharsets.UTF_8));
            for (String s : settings) {
                url.append('&').append(s);
            }
            HttpRequest.Builder b = HttpRequest.newBuilder(URI.create(url.toString()));
            if (authHeader != null) {
                b.header("Authorization", authHeader);
            }
            return b;
        }
    }

    private DailyFeatureJob() {
    }
}
