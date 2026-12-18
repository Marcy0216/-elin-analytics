# Elin Analytics v2.6 — 注目アイテムと検索一覧を分離

- 上部の独立した表に「願いの魔法書」「願いの杖」「ジュア水」をこの順で常時表示します。
- 下部のアイテム一覧で検索、種類指定、並び替え、お気に入り指定が可能です。上部の3行の表示や並び順には影響しません。
- 下部でも注目3種を検索できます。全種類の一覧では、個数・スタック数・出現階数が一致する注目対象と同一のアイテム／魔法別行を重複表示しません。種類指定またはお気に入り絞り込みで元の行も確認できます。
- 集計対象（すべて／床落ち／設置物）、詳細な分析条件、参考指標表示は両方に適用されます。
- 表の主要列、配色、集計方法、条件別比較、推移、出現履歴はv2.5と同様です。
- 集計処理はv2.4〜v2.5と同一のものを同梱しています。既にv2.4以降の公開データに更新済みなら再集計不要です。

## 更新手順

1. AutoPublish.bat等を停止。
2. ZIPを D:\-elin-analytics に展開・上書き。
3. v2.2/v2.3から更新の場合は UpdateOnce.bat を実行。v2.4以降の集計データがあれば省略可。
4. StartDashboard.bat で確認。
5. PowerShellで以下を実行。

```powershell
cd D:/-elin-analytics
git add analytics.py test_analytics.py docs/index.html docs/app.js docs/style.css docs/data.json UPDATE_v2_6.md
git status --short
git commit -m "Elin Analytics v2.6 separate watch table"
git push
```

6. 公開ページを再読み込みして AutoPublish.bat を再開。

ZIPには既存の設定、DB、CSV、data.json、バッチ類を含めていません。MOD更新も不要です。Python集計テストと模擬データのJSテストを通過。実機ブラウザ表示未確認。
