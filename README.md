# Elin Analytics v2.2（巻物・杖・ポーション等の効果別集計）

ExtendedDetector 詳細デバッグ v2 のCSVを読み取り、スマホで閲覧できる静的サイトとPC用SQL分析画面を提供します。Elin本体やMODの変更は不要です。Python標準ライブラリのみ使用（Python 3.10以降推奨）。外部CDNも不要。

## v2.2 更新手順（すでにGitHub Pages運用中の方向け）

この差分ZIPには更新対象のソースのみを含みます。既存の `docs/data.json`、
`settings.json`、`private/analytics.sqlite3`、元CSV、Git履歴は上書き・削除しません。
ExtendedDetector v2のMODはそのまま利用できます。

1. AutoPublish、UpdateOnce、AutoUpdateLocal等の集計バッチを停止する。
   念のため現在の作業フォルダ、特に private をバックアップする。
2. このZIPを既存のGit作業フォルダ（例 D:/-elin-analytics）へ展開・上書きする。
3. `UpdateOnce.bat` を実行する。初回は既存SQLiteの全有効フロアから
   効果別集計を自動的に再構築する。処理中の進捗を確認し、完了まで待つ。
   生データ・既存の魔法書・願い・設置状態集計は変更しない。
4. `StartDashboard.bat` を開き、アイテム検索の「種類」で
   「巻物・杖・薬などの効果別」を選択する。必要なら「床落ちのみ」を選択。
   個別行の「比較」ボタンで条件別比較の対象を変更できる。
5. PowerShellで以下を実行し、公開する（GitHub側の設定変更は不要）。

```powershell
cd D:/-elin-analytics
git add analytics.py schema_v2.py effect_details.py effect_elements.json test_analytics.py README.md docs/index.html docs/app.js docs/data.json
git status --short
git commit -m "Elin Analytics v2.2 effect breakdown"
git push
```

ステージ対象に private、CSV、settings.json が含まれていないことを確認。
デプロイ完了後、スマホで公開ページを再読み込み。
以後は従来どおり AutoPublish.bat で更新できます。

### 効果別の仕組み

- v2ログの `ref_val` をElement IDとして使用するのは、ゲームの
  TraitScrollRandom、TraitRodRandom、TraitPotionRandom、TraitPerfume、および
  対応する既知のアイテムIDに限る。剥製などの ref_val は効果とみなさない。
- 魔法書の既存 `spell_id` 集計はそのまま維持。願いの魔法書・杖の集計も変えない。
- 効果別行は `kind=effect`、既存のJSON/CSVの `spell_id` 列には効果のElement IDを格納。
  アイテム合計（kind=item）と効果別（kind=effect）は重複するので合算しない。
  それぞれの効果で出現フロア数、スタック数、総個数、個数基準の効率を算出する。
- Element名とaliasは同じIDのログに記録済みならその値を優先し、それ以外は同梱の
  `effect_elements.json`（EA 23.365のS/R/P/F対象Elementの参照表）の名称を使う。
  元データ: https://github.com/pocke/elin-chara-viewer/blob/master/db/EA%2023.365/elements.csv
  別バージョンやMODのElementで名称が変わっている場合は表示と実際の名称が異なることがある。
  参照表にないIDは「Element #ID」、未記録等は「効果不明」として別に集計し、
  過去の未記録IDを推定で補わない。
- v2.1 DBの `effect_stats` がなければ初回のみ原子的に再構築し、以後は差分更新。
  中断した場合は次回のUpdateOnceで再試行する。既存DBの削除やCSVの再取り込みは不要。
- PC限定SQLの `valid_effect_items` ビューと「巻物・杖・薬などの効果別」プリセット、
  スタンドアロンの schema_v2.py のCSV集計も新しい効果別項目に対応。
- 未更新の古い公開JSONも引き続き表示できる。効果別が表示されない場合はPCで
  更新を実行し docs/data.json を公開する。

---

## 完全版の使い方（GitHub Pages準備済みの場合）

以下は旧版の完全版を新規セットアップする場合の補足です。v2.2差分更新では上記の手順だけを実施してください。ExtendedDetector 詳細デバッグ v2 のMODは別途ゲーム側に導入済みのものを使います。

### 0. 既存データを保護する

既にPC側でElinAnalyticsを運用している場合、全バッチを終了し、現在のフォルダをバックアップしてください。ZIPの `docs/data.json` は空の初期ファイルです。**既存の `docs/data.json` が実データを持つなら上書きせず残してください。** `.git`、`settings.json`、`private/analytics.sqlite3`、CSVは削除しないでください。ZIPにこれらの個人データは含まれません。

### 1. GitHubリポジトリとPCの作業フォルダを接続する

Git for Windows と Python 3.10以降をインストールし、PowerShellで以下を確認します。

```powershell
git --version
py -3 --version
```

すでにPCにGit接続済みのElinAnalyticsフォルダがある場合は、そこで `git remote -v` と `git status --short` を実行し、公開先のリポジトリであることを確認します。新規cloneやgit initは不要です。既存変更がある場合は先に内容を確認・整理してください。

まだない場合は、GitHubの対象リポジトリの Code → HTTPS でURLをコピーします。PowerShellで次を実行します（例。YOUR_NAMEとリポジトリ名は実際の値に変更）。

```powershell
cd D:\
git clone https://github.com/YOUR_NAME/elin-analytics.git ElinAnalytics
cd ElinAnalytics
```

既存のフォルダと衝突する場合は、別名の空いているフォルダへcloneしてください。リポジトリの履歴が残るため、既存サイトを再度git initする必要はありません。GitHub Pagesの公開ブランチがmainであることを確認します（`git branch --show-current`）。既存リポジトリのブランチを不用意に改名しないでください。

### 2. ZIPを作業フォルダに展開する

ZIPの中身をその作業フォルダに展開します。analytics.pyとdocsが作業フォルダ直下になるようにしてください。二重フォルダにしないでください。
既存の公開データを残す場合は、docs/data.jsonだけ上書きしないでください。

### 3. MODのCSV保存場所を設定する

ExtendedDetectorのフロア生成・アイテム出現記録をONにし、新規生成ダンジョンに入場してCSVを生成します。例:

```text
D:/SteamLibrary/steamapps/common/Elin/BepInEx/config/ExtendedDetector.Debug/v2/
```

`floors_*.csv`、`items_*.csv`があるフォルダを確認してください。CSVを作業フォルダやGitHubへ移動する必要はありません。

`Setup.bat` をダブルクリックし、開いた `settings.json` の log_folder を実際の保存先に変更・保存します。Windowsパスには / を使うと簡単です。

```json
{
  "log_folder": "D:/SteamLibrary/steamapps/common/Elin/BepInEx/config/ExtendedDetector.Debug/v2",
  "interval_seconds": 900,
  "max_json_mib": 20,
  "publish_history": true
}
```

公開用履歴に実際の日時を含めたくない場合は publish_history を false にします。時間帯別集計は引き続き公開されます。既に公開された履歴は過去のGit履歴に残る可能性があります。

### 4. 実データをPCで集計・確認する

`UpdateOnce.bat` をダブルクリックし、取り込み・新規有効試行・JSONの件数表示を確認します。v1のDBが存在する場合、自動で設置状態別データを移行します。v2のDBは再構築不要です。
`StartDashboard.bat` を起動し、http://127.0.0.1:8765 を開き、フロア生成数とアイテム検索を確認します。問題がなければ公開へ進みます。

### 5. 初回またはアプリ更新時のコード・集計データを公開する

作業フォルダでPowerShellを開き、次を実行します。全てを無条件追加する git add . は使わず、公開するファイルを明示します。

```powershell
git add .gitignore README.md analytics.py schema_v2.py effect_details.py effect_elements.json local_server.py test_analytics.py settings.example.json Setup.bat UpdateOnce.bat StartDashboard.bat AutoPublish.bat AutoUpdateLocal.bat PublishOnce.bat docs/index.html docs/style.css docs/app.js docs/data.json docs/.nojekyll
git status --short
```

settings.json、private、CSV、SQLiteなどが追加されていないこと、無関係の変更がステージされていないことを確認してから:

```powershell
git commit -m "Install Elin Analytics v2.2"
git push -u origin main
```

既に同じ内容がコミット済みなら、新規コミットが不要な場合があります。認証が出たらGit Credential Managerのブラウザ認証を使ってください。ユーザー名・メール未設定なら git config user.name と git config user.email を設定します（公開したくないメールはGitHubのnoreplyを使用）。pushが拒否された場合は強制pushせず、エラー内容を確認します。

GitHub Pagesの Settings → Pages → Build and deployment が Deploy from a branch / main /docs になっていることを確認してください。既にこの設定で公開済みなら変更不要です。ActionsのPagesデプロイ完了後、Visit siteで公開URLを開き、ブラウザの再読み込みで集計内容を確認します。

### 6. 以後の更新

- `PublishOnce.bat`: 1回だけCSVの差分集計・公開。手動更新に便利。
- `AutoPublish.bat`: 起動中、既定15分ごとにCSVを差分集計し、docs/data.jsonに変更があればcommit/push。PCを再起動した場合は再起動が必要です。
- `AutoUpdateLocal.bat`: PC内のみの自動更新。GitHubへpushしません。
- `StartDashboard.bat`: PC内の閲覧専用。集計処理は実行しません。

集計用バッチ（UpdateOnce / PublishOnce / AutoPublish / AutoUpdateLocal）は同時起動しないでください。閲覧用StartDashboardは集計中も使えます。PCの電源を切ってもGitHub上の最後の公開データは閲覧できますが、新しいデータは更新されません。

公開用JSONは集計データであり、ゲーム内名称や出現数・時間帯等は誰でも閲覧できます。CSV、DB、設定ファイルは公開しないでください。

### 個数基準の入手効率（v2.1）

- 出現フロア数（hits）: 対象が1個以上出現した異なるフロア数。
- 出現率（%）: 出現フロア数 × 100 ÷ 有効生成数。
- 総出現個数（units）: すべてのスタックのunit_countを合計。同じ階に複数個あれば、実際の個数分を計上する。
- 100階あたりの個数（units_per_100_floors）: 総個数 × 100 ÷ 有効生成数。100を超える場合もある。割合ではなく個数の密度。
- 1個あたりの平均生成階数（floors_per_unit）: 有効生成数 ÷ 総個数。1を下回る場合もある。実測平均なので次の1個が出るまでに必要な階数の保証ではない。
- 出現1階あたりの平均生成階数: 有効生成数 ÷ 出現フロア数（既存指標）。個数基準とは別。
- 例: 100階のうち2階で3個と5個が出現した場合、出現率2%、総個数8個、8個/100階、12.5階/個。
- 出現0個の場合、100階あたりは0、1個あたりは算出不可（画面では「—」、CSVは空欄）。有効生成数0の場合、比率も算出不可。
- 願いの集計カード、アイテム検索、CSV、条件別比較（願いの魔法書・杖・魔法書全種）に追加。PC版の集計対象別SQLプリセットも同様の指標を出力する。
- 既存v2公開JSONの総個数を使うため、今回の指標追加ではJSON容量は増えない。v1公開JSONの場合は「すべて」のみ利用可能（設置状態別はv2形式へ更新）。
- 生成の推移グラフは従来通りフロア数基準。過去の公開JSONには時間帯ごとの総個数が含まれていないため、個数効率は条件別比較で表示する。

### 集計対象について

- すべて: マップ上の全Thing（設置状態不明も含む）。
- 床落ちのみ: CSVのinstalledがFalseまたは0（未設置）。
- 設置物のみ: CSVのinstalledがTrueまたは1（設置済み）。
- 集計対象は総スタック数・総個数・アイテム検索・願いの出現率・推移・比較・履歴・CSV出力に反映されます。フロア生成数、生成数の推移、セッション数は変化しません。
- 出現率の分母は現在のゾーン・階層等の条件に合う全有効フロア（対象アイテムがゼロのフロアを含む）。同じフロアに複数スタック、または未設置と設置済みの両方があっても「すべて」の出現フロア数は一度だけ数えます。状態別出現率は合算できません。
- installedが空欄・不明なアイテムは、状態別集計から除外し「すべて」に含めます。対象フロアの不明個数を画面に表示します。
- 旧形式の公開JSONは「すべて」のみ表示でき、状態選択は無効です。更新データ生成後に切り替え可能になります。
- PCの任意SQLにはWeb表示条件を自動適用しません。追加した「集計対象別・アイテム入手効率」プリセットは集計対象を反映します（他のフロア条件は任意SQLで指定してください）。
- 状態別集計の追加で公開JSONは以前より大きくなります。既定の20 MiBを超える場合は公開済みデータを維持してエラーになります。サイズ・長時間稼働を確認してから上限や公開範囲を見直してください。

## 1. PCで確認

1. ZIPを専用フォルダへ展開（Elinや記録フォルダの中ではなく別のフォルダを推奨）。Python 3とGit for Windowsをインストール。PCのみで見る場合Gitは不要です。
2. `Setup.bat` を実行し、開いた `settings.json` の `log_folder` を実際の `BepInEx/config/ExtendedDetector.Debug/v2` に変更します。Windowsパスは `D:/...` のように `/` を使うとJSONのエスケープ不要です。保存して閉じます。
3. `UpdateOnce.bat` で初回取り込み。件数とエラーを確認します。
4. `StartDashboard.bat` で http://127.0.0.1:8765 を開きます。ローカル専用SQL機能はここだけ表示します。
5. 自動更新は `AutoUpdateLocal.bat`。ウィンドウを閉じるか Ctrl+C で停止。公開用自動更新とは同時起動しないでください。

## 2. GitHub Pages（公開）

公開サイトは誰でも閲覧できます。集計結果にはゲーム内条件、生成時刻（UTCの時間帯、願いの出現履歴は既定で詳細時刻）、ハッシュ化したセッション識別子、出現数等が含まれます。個人名等を含むゲーム内名称がないか確認してください。`publish_history: false` で個別出現履歴を除外できますが、時間帯別集計は公開されます。既に公開した履歴はGitの履歴にも残る可能性があります。

1. GitHubで新規の公開リポジトリ `elin-analytics` を作ります（READMEなどは追加せず空で作成）。
2. 展開フォルダでPowerShellを開き、下記を実行します。`YOUR_NAME` をご自身のGitHub名に置換します。Gitの初回認証はGit Credential Manager等の通常の認証手順を利用します。資格情報は設定ファイルに保存しません。

```powershell
git init -b main
git add .gitignore README.md analytics.py schema_v2.py effect_details.py effect_elements.json local_server.py test_analytics.py settings.example.json Setup.bat UpdateOnce.bat StartDashboard.bat AutoPublish.bat AutoUpdateLocal.bat PublishOnce.bat docs
git status --short
git commit -m "Initial Elin Analytics"
git remote add origin https://github.com/YOUR_NAME/elin-analytics.git
git push -u origin main
```

初回コミット前に `git status --short` を見て、CSV、SQLite、settings.json、private/ が追加されていないことを確認してください。`docs/data.json` は公開用集計データです。Gitの user.name/user.email が未設定なら設定してください。メールアドレスを公開したくない場合はGitHubのnoreplyアドレスを使ってください。

3. GitHub リポジトリの Settings → Pages → Build and deployment → Source: Deploy from a branch → main /docs → Save。
4. 発行された URL（通常 `https://YOUR_NAME.github.io/elin-analytics/`）をスマホで開きます。公開反映には遅延があります。
5. `AutoPublish.bat` を実行すると、新規CSVを差分取り込みして公開JSONを更新し、`docs/data.json` だけcommit/pushします。既定15分間隔（最低10分）。変更なしの場合は新規コミットしません。PC停止中でも最後に公開された集計は見られます。Git pushが失敗した場合はエラーを出し次の周期に再試行します。PCを再起動した場合は再実行してください。必要ならWindowsタスクスケジューラで `py -3 analytics.py --loop --publish` を本フォルダを作業ディレクトリとして起動できます（最初に手動のGit認証を完了すること）。

## 分析内容

- 設置状態＋13条件（ゲームバージョン、ゾーン、階層、危険度、ContentLv、バイオーム、専門領域等、セッション）を組み合わせて絞り込み。
- 出現フロア数、出現率、スタック数、総個数、実測出現間隔、注目3対象のWilson 95%信頼区間。
- 検索、並べ替え、お気に入り、CSV出力、条件別比較、時間帯別推移、集計対象ごとの願いの直近500件の公開履歴（画面では条件に合う最新100件）。
- ローカルSQL画面：品質、素材、座標のヒートマップ、願いの詳細等のプリセットと任意の読み取りSQL。最大1000結果行・20秒程度のクエリ制限（長時間検索は中断）。
- 公開画面には品質・素材・座標など生データの任意集計はありません。PC側のSQLで分析できます。出現が一度もない一般アイテムは一覧に含まれません（願い2種と魔法書全種はゼロでも表示）。
- ログの魔法IDは主に魔法書。巻物・魔法杖・ランダムポーション・香水は効果ID（ref_val）から独立集計。願いの杖は item_id = rod_wish で集計。出現率の分母は完全な生成フロアだけ。宝箱内・NPC所持品・生成されなかったものは対象外。
- `private/analytics.sqlite3` は集計用DBと全ての取り込み済み生データを保持します。`valid_floors`, `valid_items` は完全な試行のみ。`floors`, `items` は不完全な試行を含む生データです。元CSVは削除・変更しません。

## 大容量と注意事項

- ファイルごとにバイト位置を保存して追記分のみ読み込みます。完全な改行終端とCSVレコードを待ち、フロアのマーカーとアイテム数・個数が一致した試行だけを集計します。集計と有効化はトランザクションで行います。ログは追記専用であることが前提です。古いCSVの削除・修正はDBに反映されません。移動・編集や再集計が必要ならアプリを停止し、`private` を別名に退避して全CSVから再作成してください。重複試行IDは同一データとみなします。
- 公開JSONは既定20 MiBを上限とし、超過時は公開済みデータを維持してエラーにします。セッション数や条件数が多い場合は公開対象の絞り込み/分割の追加が必要になります。Gitリポジトリも履歴で肥大化するため定期的にサイズを確認してください。ブラウザは集計JSONのみを読み込みます。
- GitHub Pagesはソフト上限10ビルド/時等があるため既定15分更新。公開反映は即時ではありません。GitHub Docs: https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits
- ローカルサーバーは127.0.0.1のみ。インターネットやLANへ直接公開しないでください。データベースを外部に送信しません。
- `python -m unittest -v test_analytics.py` で模擬CSVの差分・分割・不完全行・ゼロフロア・重複防止・状態別集計・旧DB移行・公開上限のテストが実行できます。実際のWindows/Elinでの長時間稼働とGitHubデプロイは利用環境で確認が必要です。
