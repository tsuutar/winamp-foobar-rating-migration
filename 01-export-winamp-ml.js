/*
  Winampのメディアライブラリデータ（main.dat, main.idx）を
  JSON形式でエクスポートするスクリプト
  node-nde パッケージを使用
*/
const path = require("path");
const NDE = require("node-nde");
const fs = require("fs");
const datPath = path.join(__dirname, "main.dat");
const idxPath = path.join(__dirname, "main.idx");

const ndeReader = NDE.load(datPath, idxPath);

let library = ndeReader.readAll();

// 出力ファイル (UTF-8)
const outPath = path.join(__dirname, "winamp-maindat.json");
try {
  fs.writeFileSync(outPath, JSON.stringify(library, null, 2), "utf8");
  console.log(`Wrote ${outPath}`);
} catch (err) {
  console.error(`Failed to write ${outPath}:`, err);
  process.exit(1);
}
