# Elin Analytics v2.8 — 完全版

ExtendedDetector 詳細デバッグ v2 の CSV を PC 内の SQLite に取り込み、
GitHub Pages で集計データを閲覧する非公式ツールです。
v2.7.1 の画面・集計機能を引き継いだ総入れ替え用パッケージです。
Elin 本体・MOD の変更は不要です。

## 1. 総入れ替え（D:\-elin-analytics）

**古いフォルダをいきなり完全削除しないでください。**
`.git` には現在の GitHub リポジトリとの接続、履歴、ブランチ設定が入っています。
`private` にしか残っていない古いログがある場合は、DB を消すと復元できません。

1. AutoPublish / AutoUpdateLocal / StartDashboard / UpdateOnce などをすべて終了します。
2. PowerShell で古いフォルダを日付付きの別名に変更し、バックアップとして残します。

   ```powershell
   cd D:/
   $backup = "D:/-elin-analytics-backup-" + (Get-Date -Format yyyyMMdd-HHmmss)
   Move-Item -LiteralPath 'D:/-elin-analytics' -Destination $backup -ErrorAction Stop
   New-Item -ItemType Directory -Path 'D:/-elin-analytics'
   ```

3. この ZIP の中身を新しい `D:\-elin-analytics` へ直接展開します。
   `analytics.py`、`Setup.bat`、`docs` が直下に並ぶ状態にします。
4. 同じ PowerShell で、以前の Git 接続と設定を戻します。

   ```powershell
   if (Test-Path -LiteralPath "$backup/.git") {
       Copy-Item -LiteralPath "$backup/.git" -Destination 'D:/-elin-analytics/.git' -Recurse -Force
   }
   if (Test-Path -LiteralPath "$backup/settings.json") {
       Copy-Item -LiteralPath "$backup/settings.json" -Destination 'D:/-elin-analytics/settings.json' -Force
   }
   cd D:/-elin-analytics
   git remote -v
   git status --short
   ```

5. DB は次のどちらかを選択します。

   - **完全再構築（推奨：全期間の元 CSV が現存する場合）**: `private` を戻さず、UpdateOnce.bat で最初から取り込みます。
   - **旧 DB を維持（過去 CSV を削除済みの場合）**: すべての旧ツールが停止していることを確認し、旧 `private` をフォルダごとコピーしてから UpdateOnce.bat を実行します。v2.8 が既存の生データを自動で再検証し、全集計を再構築します。

   ```powershell
   # 旧DBを維持する場合のみ
   Copy-Item -LiteralPath "$backup/private" -Destination 'D:/-elin-analytics/private' -Recurse -Force
   ```

6. Setup.bat でログ場所を確認し、UpdateOnce.bat を実行します。初回は時間がかかることがあります。
7. StartDashboard.bat で `http://127.0.0.1:8765/` を開き、総生成数・祠・願い・ジュア水を確認します。
8. 問題なければ下記の GitHub 更新を行い、PC・スマホで表示を確認します。
   バックアップは十分に確認してから削除してください。

すでに旧フォルダを削除して Git 接続がない場合は、既存 GitHub リポジトリを別の空フォルダへ clone し、その .git を新しい作業フォルダに戻すか、clone 先にこの ZIP を展開してください。

ZIP の `docs/data.json` は空の初期データです。実測値やデモ値は含まれていません。
**集計して内容を確認するまでは GitHub に push しないでください。**
旧 DB 使用時、CSV のパスが変更されていないことを確認してください。

## 2. 動作環境・設定

- Windows、Python 3.11 以降を推奨（詳細 SQL の資源制限には 3.11 以降が必要）
- Python 標準ライブラリのみ使用。追加ライブラリ、CDN 不要。
- GitHub Pages へ公開するときのみ Git for Windows と既存の認証が必要。
- 元 CSV は MOD のログフォルダに置いたままで構いません。

`settings.json`（初期値）:

```json
{
  "log_folder": "D:/SteamLibrary/steamapps/common/Elin/BepInEx/config/ExtendedDetector.Debug/v2",
  "interval_seconds": 900,
  "max_json_mib": 20,
  "publish_history": true,
  "public_hour_days": 0
}
```

| 設定 | 説明 |
|---|---|
| log_folder | floors_*.csv / items_*.csv があるフォルダ。Windows パスは / 推奨 |
| interval_seconds | 自動更新間隔（秒）。既定900秒、最短600秒 |
| max_json_mib | 公開 JSON の上限。超過したときは直前の正常な JSON を維持 |
| publish_history | true/false。注目アイテムの詳細な出現日時の公開有無 |
| public_hour_days | 0=全時間帯、30/90など=最新記録から指定日数の時間別グラフのみ公開 |

古い設定ファイルに `public_hour_days` がなくても既定値の0として動きます。
期間を設定しても総生成数・出現率・総個数・条件別比較・ローカル DB は全期間のままです。
グラフは指定された期間内の累計で、画面に範囲を表示します。
履歴の公開設定とは独立しています。JSON 上限の80%を超えると警告します。
集計行やセッション自体が非常に多い場合、期間を短縮しても上限を超えることがあります。

## 3. バッチ一覧

| ファイル | 機能 |
|---|---|
| Setup.bat | Python の確認と設定編集 |
| UpdateOnce.bat | 1回のみ差分集計（公開しない） |
| StartDashboard.bat | PC用ダッシュボード・読み取り専用SQL |
| AutoUpdateLocal.bat | 定期的なローカル更新 |
| PublishOnce.bat | 1回だけ差分集計とGit公開 |
| AutoPublish.bat | 定期的な差分集計とGit公開 |
| RunTests.bat | Python自動テスト |
| schema_v2.py | スタンドアロンのCSV集計（別フォルダに analysis.sqlite3 を生成） |

集計と公開は OS の排他ロックで保護します。同時に起動した場合は後から起動した処理がエラーになります。
閲覧専用の StartDashboard は集計中も利用できます。自動更新は Ctrl+C で停止します。

## 4. GitHub Pages の更新

既存 Git 接続を戻した場合はリポジトリを作り直す必要はありません。
`git remote -v`、`git branch --show-current` で公開先を確認してください。

UpdateOnce.bat と StartDashboard.bat で集計結果を確認してから、PowerShell で:

```powershell
cd D:/-elin-analytics
git add -- .gitignore README.md UPDATE_v2_8.md analytics.py schema_v2.py effect_details.py effect_elements.json shrine_details.py local_server.py test_analytics.py test_v28.py test_web.js settings.example.json Setup.bat UpdateOnce.bat StartDashboard.bat AutoPublish.bat AutoUpdateLocal.bat PublishOnce.bat RunTests.bat docs/index.html docs/app.js docs/style.css docs/data.json docs/.nojekyll
git rm --ignore-unmatch -- UPDATE_v2_7.md UPDATE_v2_7_1.md
git status --short
git diff --cached --stat
```

ステージした内容を確認し、問題なければ:

```powershell
git commit -m "Elin Analytics v2.8 full update"
git push
```

upstream が未設定なら、実際の公開ブランチと公開先を確認して手動で設定してください。
新規作成時のみ `git init -b main`、`git remote add origin <自分のリポジトリURL>`、初回 `git push -u origin main` を実施します。
GitHub Pages は対象ブランチの /docs を公開する設定を維持します。
以後は AutoPublish.bat を再開できます。

`private`、`settings.json`、生CSV、SQLite を Git に追加しないでください。
`git add .` や強制 push は使用しないことを推奨します。
AutoPublish は docs/data.json 以外に変更・未公開コミットがある場合は自動公開しません。
同じデータで未公開コミットがなければ push も行いません。
過去に公開済みの情報は Git 履歴に残る可能性があります。

## 5. 集計の意味

- 生成回数: CSVのフロアマーカーと全アイテムの件数・個数・連番・セッションが一致する有効試行。
- 出現階数: 同一試行・同じ対象を1階と数える。出現率 = 出現階数 / 全有効生成数。
- 総出現個数: スタックの unit_count 合計。
- 1個あたりの平均生成回数 = 全有効生成数 / 総出現個数。出現0個は計算不可。
- 1回あたり平均個数 = 総出現個数 / 全有効生成数。複数個出現する場合は1を超える。
- 床落ちのみ: installed が false または0。
- 設置物のみ: installed が true または1。
- 状態不明は「すべて」のみに含む。いずれの状態でもフロア数の分母は同じ。
- アイテム合計・魔法別・効果別・祠別・注目対象は重複するため、合算しない。

魔法書の判定は既知の ID 372 または spellbook を含む Trait 名。
個別魔法は有効な spell_id が必要。未知の魔法書 ID かつ Trait が未記録の場合、正確な分類はできません。
願いの魔法書・杖とジュア水の集計・推移・履歴は、すべて同じ有効アイテムから算出。
祠は statue_power の ref_val と UID・Unity装飾タグを除いた表示名で集計。
槌の変換先素材は表示名から保持し、本体素材を使って推定しません。
表示名の ★ は名称の一部として保持します。生CSVは変更しません。

効果別集計は既知の対象ID・Traitに限定し、ログ内の同じElement IDの名称を優先、
次に同梱 effect_elements.json（EA 23.365 の参照表）、最後に未知ID表示を使用。
辞書にないIDやログに存在しない情報を推定しません。

## 6. データ保護・異常時の復旧

- CSV は追記専用を想定し、末尾の書き込み途中レコードは次回再試行。
- 同じ主キー・同じ内容の重複行は無視、異なる内容や集計済み試行に対する新規アイテムはエラー。
  異常ログを黙って取り込まない方針のため、その更新回は停止し、直前の公開JSONを維持します。
- ヘッダー、ファイル識別情報、ファイルサイズ・更新時刻、前回読み込み位置の直前64KiBのハッシュを検査。
  追記以外の変更を検出したら CSV を確認してください。これらは全過去バイトの完全照合ではありません。
  旧バージョン DB のカーソルは初回に現在のファイルを検証基準として登録します。
- データを修正・置換したり、ログIDが衝突した場合は、旧 private を別フォルダに退避し、
  元CSVが全期間そろっていることを確認した上で、新規DBに再構築してください。
- 既存DBは初回移行で生データ・カーソルを維持しながら集計を再検証します。
  継続不可能な不完全試行は pending に残ります。旧データに含まれる矛盾が原因で総数が変わる場合があります。
- JSON を原子的に置き換え、上限超過・集計エラー時には前回の正常な JSON を維持します。
- ローカルSQLは127.0.0.1にのみ公開、読み取り専用・時間・行数・サイズ・同時実行制限あり。
  他の端末に公開する目的でバインド先を変更しないでください。

## 7. テスト

```powershell
py -3 -m unittest -v
```

Node.js がある場合は別途 `node test_web.js` でJS集計ロジックを確認できます。
Node.jsは通常運用に不要です。
