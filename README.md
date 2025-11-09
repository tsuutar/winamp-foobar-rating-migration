# Winamp → foobar2000 再生統計・レーティング移行ツール

## 概要

Winamp で付けていた再生回数やレーティングなどの情報を、foobar2000 の PlaybackStatistics へ移行するためのスクリプト

## 主な機能

- Winamp の各トラックと foobar2000 XML の各 Entry を「ファイル名（basename）」で照合してマージ
- 再生回数・レーティング・追加日・最終再生日などの属性を Winamp データから変換
- マッチしなかった Entry や近いファイル名候補を標準出力に表示

## 必要なファイル

- `winamp-maindat.json` : Winamp のメディアライブラリデータベース（JSON 形式）
- `foobar_playback_stat.xml` : foobar2000 の PlaybackStatistics データベース（XML 形式）

## 使用方法

1. 環境準備

   ```
   # リポジトリをクローン
   git clone https://github.com/tsuutar/winamp-foobar-rating-migration.git
   cd winamp-foobar-rating-migration

   # nodejs環境準備
   npm install
   ```

2. Winamp のメディアライブラリデータベース(NDE)を取得し、コピーする

   - `%AppData%\Winamp\Plugins\ml\main.dat`
   - `%AppData%\Winamp\Plugins\ml\main.idx`

3. メディアライブラリデータベース(NDE)からデータ抽出し、`winamp-maindat.json` を作成

   ```
   node 01-export-winamp-ml.js
   ```

4. foobar2000 から Playback Statistics をエクスポート `foobar_playback_stat.xml`

   - 予め曲を登録しておく
   - Playback Statistics プラグインをインストール
   - Library -> Playback Statistics -> Export statistics to XML... → Fullbackup よりエクスポート
   - ※この XML データを書き換えて Import することで移行を成功させます

5. 変換を実行し、 `foobar_playback_stat_winamp.xml` を出力

   ```
   python 02-convert-winamp-foobar.py --winamp-json winamp-maindat.json --xml-base foobar_playback_stat.xml --out foobar_playback_stat_winamp.xml
   ```

   **入力**

   - `--winamp-json` : Winamp の JSON ファイルパス
   - `--xml-base` : foobar2000 の PlaybackStatistics XML ファイルパス
   - `--out` : 変換後の XML 出力先ファイル名

   **出力**

   - 指定した`--out`ファイル（例: foobar_playback_stat_winamp.xml）に変換結果が保存
   - マッチしなかった Entry や近いファイル名候補は標準出力に表示されます。

6. foobar2000 で `foobar_playback_stat_winamp.xml` をインポート

## 注意事項

- Winamp JSON が配列でない場合や、foobar XML のルートが PlaybackStatistics でない場合はエラーになります。
- 変換後の XML は UTF-8・LF 改行で出力されます。
