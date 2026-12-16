# ドキュメント目次

福岡県全域を対象にした「初心者ドライバー向け練習ルート」アプリのドキュメントです。
ステップ1・2の分析（スコアの分布、α の比較など）は、福岡市中央区（六本松〜天神）で行ったときの値です。

## 読む順番

| # | 資料 | 内容 | こんなときに読む |
|---|---|---|---|
| 1 | [機能一覧](01-features.md) | 9つの機能の概要と入出力 | まず全体をつかみたい |
| 2 | [データフロー](02-data-flow.md) | データの形がどう変わっていくか（実データの例つき） | 「何が」流れているか知りたい |
| 3 | [ライブラリと用途](03-libraries.md) | 使っているライブラリと、どの機能で何に使うか | 依存関係を知りたい |
| 4 | [処理の流れ](04-processing-flow.md) | 関数の呼び出し順（ライブラリと自作コードを色分け） | 「誰が」処理しているか知りたい |
| 5 | [数学的な処理](05-math.md) | 線形結合・多目的最適化・球面幾何・統計など | 計算の根拠を知りたい |
| 6 | [機能別の詳細](features/) | 機能ごとの処理・コード・テスト | 特定の機能を深く知りたい |
| 7 | [設計書](design/) | 設計判断とその根拠、実データでの検証結果 | 「なぜ」そう作ったか知りたい |
| — | [例外処理の方針](error-handling.md) | 失敗したときにどこで捕まえ、何に変え、誰に何を見せるか | エラーの扱いを足す・直すとき |
| — | [Ruby 経験者向け Python の書き方](python-for-rubyists.md) | コードに出てくる Python 固有の書き方と Ruby の対応 | Python の書き方で迷ったとき |

## 資料の役割分担

```
「何をしているか・どう動くか」          「なぜそうしたか」
  01〜05, features/        ──リンク──▶   design/
```

- 解説資料（01〜05、features/）は、**今のコードが何をしているか**を説明します。
- 設計書（design/）は、**判断の理由と、実データで試した結果**を記録します。
- 同じ説明を2か所に書かず、解説資料から設計書へリンクします。

## 機能別の詳細（features/）

| # | 機能 | 担当 |
|---|---|---|
| 1 | [道路グラフの取得](features/01-fetch.md) | backend |
| 2 | [リスクスコア](features/02-scoring.md) | backend |
| 3 | [ルート探索](features/03-routing.md) | backend |
| 4 | [要注意ポイント](features/04-caution.md) | backend |
| 5 | [GeoJSON 出力](features/05-export.md) | backend |
| 6 | [データ読み込み](features/06-data-loading.md) | frontend |
| 7 | [地図表示](features/07-map.md) | frontend |
| 8 | [サイドパネル](features/08-side-panel.md) | frontend |
| 9 | [ルート API](features/09-api.md) | backend |
| 10 | [データベースと開発環境（Docker Compose）](features/10-database.md) | backend |
| 11 | [交通事故データの取り込み](features/11-accident-import.md) | backend |
| 12 | [事故の道路への割り当て](features/12-accident-assignment.md) | backend |
| 13 | [事故件数のスコアへの反映](features/13-accident-risk.md) | backend・frontend |
| 14 | [練習シーンの候補地](features/14-practice-spots.md) | backend |
| 15 | [経由地の選択（練習シーン）](features/15-waypoints.md) | backend・frontend |
| 16 | [このルートで練習できること](features/16-practice-skills.md) | backend・frontend |
| 17 | [ルートの案内リスト](features/17-route-steps.md) | backend・frontend |
| 18 | [走行のデモ](features/18-demo-drive.md) | frontend |
| 19 | [車の目線のプレビュー（試作）](features/19-driver-view.md) | frontend |
| 20 | [ストリートビューへのリンク](features/20-streetview-link.md) | frontend |

## 設計書（design/）

- [ステップ1：道路データ取得・リスクスコア・ルート探索](design/step1.md)
- [ステップ2：React + TypeScript による地図表示](design/step2.md)
- [ステップ3（3a・県全域化 実装済み、3b 実装中）：地点の選択・交通事故データ・練習シーン](design/step3.md)
- [ADR-001：backend のパッケージを core / infra / app / web の4層に分ける](design/adr-001-package-layout.md)
- [ADR-002：クリーンアーキテクチャの要素は、必要になったときに足す（Next.js の BFF は今は入れない）](design/adr-002-architecture-growth.md)

## 表記のルール

- 図は [Mermaid](https://mermaid.js.org/) で書いています。GitHub 上ではそのまま図として表示されます。
- 処理の流れの図では、**灰色＝ライブラリ**、**青＝自作コード**で色分けしています。
- 数値例は、六本松駅付近 → 天神駅付近のルート（α=2）の実データです。
