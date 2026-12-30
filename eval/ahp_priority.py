# -*- coding: utf-8 -*-
"""AHP 優先權計算 (重現 Chaki & Bouguettaya, ICWS 2021 的 Table 2~5 範例)。

python3 eval/ahp_priority.py
用途：說明「基礎優先權 P_i」可以怎麼由兩兩比較矩陣推得，而不是憑感覺給分；
即時決策迴圈目前仍使用提案投影片上的權重 (rules.json)。
"""
NAMES = ["Age", "VI", "HI", "Illness"]
A = [[1, 1 / 3.0, 1 / 3.0, 1 / 7.0],
     [3, 1, 1, 1 / 5.0],
     [3, 1, 1, 1 / 5.0],
     [7, 5, 5, 1]]
RI = {3: 0.52, 4: 0.90, 5: 1.12}


def ahp(matrix):
    n = len(matrix)
    gm = []
    for row in matrix:
        product = 1.0
        for v in row:
            product *= v
        gm.append(product ** (1.0 / n))
    weights = [g / sum(gm) for g in gm]
    aw = [sum(matrix[i][j] * weights[j] for j in range(n)) for i in range(n)]
    lam = sum(aw[i] / weights[i] for i in range(n)) / n
    ci = (lam - n) / (n - 1)
    return gm, weights, lam, ci, ci / RI[n]


if __name__ == "__main__":
    gm, w, lam, ci, cr = ahp(A)
    for name, g, x in zip(NAMES, gm, w):
        print("%-8s 幾何平均=%.3f  權重=%.4f" % (name, g, x))
    print("權重總和=%.3f  lambda_max=%.4f  CI=%.4f  CR=%.4f  (%s)" % (
        sum(w), lam, ci, cr, "一致性可接受" if cr <= 0.1 else "需重新比較"))
