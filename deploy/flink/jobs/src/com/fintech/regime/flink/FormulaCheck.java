package com.fintech.regime.flink;

/**
 * 用固定序列打出一行特征，供和批处理公式对照。不启动 Flink。
 */
public final class FormulaCheck {
    public static void main(String[] args) throws Exception {
        int n = 80;
        if (args.length > 0 && "bench".equals(args[0])) {
            double[] closes = new double[61];
            double[] highs = new double[61];
            double[] lows = new double[61];
            double[] amounts = new double[61];
            closes[0] = 100;
            long state = 1;
            for (int i = 1; i < closes.length; i++) {
                state = (state * 1103515245L + 12345L) & 0x7fffffffL;
                closes[i] = closes[i - 1] * (1.0 + 0.001 + ((state % 1000) - 500) / 100000.0);
                highs[i] = closes[i] * 1.01;
                lows[i] = closes[i] * 0.99;
                amounts[i] = 1_000_000.0;
            }
            int loops = 5000;
            long[] samples = new long[loops];
            for (int i = 0; i < loops; i++) {
                long t0 = System.nanoTime();
                DailyFeatureJob.toJson("BENCH", "2024-04-01", closes, highs, lows, amounts);
                samples[i] = System.nanoTime() - t0;
            }
            java.util.Arrays.sort(samples);
            System.out.printf("loops %d p50_ms %.4f p99_ms %.4f%n",
                    loops, samples[loops / 2] / 1e6, samples[(int) (loops * 0.99)] / 1e6);
            return;
        }
        double[] closes = new double[n];
        double[] highs = new double[n];
        double[] lows = new double[n];
        double[] amounts = new double[n];
        for (int i = 0; i < n; i++) {
            closes[i] = 100.0 * Math.pow(1.001, i);
            highs[i] = closes[i] * 1.01;
            lows[i] = closes[i] * 0.99;
            amounts[i] = 1_000_000.0;
        }
        System.out.println(DailyFeatureJob.toJson("600519.SH", "2024-04-23", closes, highs, lows, amounts));

        double[] line = new double[25];
        for (int i = 0; i < line.length; i++) {
            line[i] = 10.0 + i;
        }
        System.out.println(DailyFeatureJob.toJson("LINE", "2024-02-05", line, line, line, amounts));

        double[] noisy = new double[n];
        noisy[0] = 100;
        long state = 1;
        for (int i = 1; i < n; i++) {
            state = (state * 1103515245L + 12345L) & 0x7fffffffL;
            double shock = ((state % 1000) - 500) / 100000.0;
            noisy[i] = noisy[i - 1] * (1.0 + 0.001 + shock);
        }
        double[] nh = new double[n];
        double[] nl = new double[n];
        double[] na = new double[n];
        for (int i = 0; i < n; i++) {
            nh[i] = noisy[i] * 1.01;
            nl[i] = noisy[i] * 0.99;
            na[i] = 1_000_000.0 + (i % 7) * 1000.0;
        }
        System.out.println(DailyFeatureJob.toJson("NOISY", "2024-04-23", noisy, nh, nl, na));
    }

    private FormulaCheck() {
    }
}
