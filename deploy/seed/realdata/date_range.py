"""打印 TSV 某日期列覆盖的 YYYYMM 区间（供灌库脚本做分区裁剪）

用法：python date_range.py <file.tsv> <date_col>
输出：<min_YYYYMM> <max_YYYYMM>，空文件输出空行
"""
import csv
import sys


def main() -> None:
    path, col = sys.argv[1], sys.argv[2]
    lo = hi = ""
    with open(path, encoding="utf-8", newline="") as f:
        rd = csv.DictReader(f, delimiter="\t")
        if col not in (rd.fieldnames or []):
            sys.exit(f"column '{col}' not in {rd.fieldnames}")
        for row in rd:
            v = (row.get(col) or "")[:7].replace("-", "")
            if len(v) != 6 or not v.isdigit():
                continue
            if lo == "" or v < lo:
                lo = v
            if hi == "" or v > hi:
                hi = v
    print(lo, hi)


if __name__ == "__main__":
    main()