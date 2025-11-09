#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
# 概要
Winampのメディアライブラリデータ（winamp-maindat.json）から
foobar2000のPlaybackStatisticsデータ（foobar_playback_stat_winamp.xml）へ変換し、
再生回数・レーティングなどをfoobar2000へ移行するツール。
一度に変換できないため、予めfoobar2000でPlaybackStatistics XMLをエクスポートし、
そのXMLを元にWinampのメディアライブラリデータをマージして新しいXMLを生成する。

# 入力・出力
- 入力:
  - `--winamp-json` : WinampのメディアライブラリJSON（例: winamp-maindat.json）
  - `--xml-base` : foobar2000のPlaybackStatistics XML（例: foobar_playback_stat.xml）
- 出力:
  - `--out` : 変換後のXML（例: foobar_playback_stat_winamp.xml）

# ファイルマッチング方法
- Winampの各トラックとfoobar2000 XMLの各Entryを「ファイル名（basename）」で一致させる
  - パス部分は無視し、ファイル名のみ小文字化して比較
  - 複数レコードが同じbasenameの場合は「lastplayが新しい方」「同じならplaycountが多い方」を優先

# foobar2000 Entryへの属性変換仕様
- `Count` : Winampの `playcount` をそのまま整数でセット（なければ0）
- `Rating` : Winampの `rating` を下記の対応表で変換しセット
  - 0 → 属性なし（出力しない）
  - 1 → 63
  - 2 → 106
  - 3 → 149
  - 4 → 191
  - 5 → 234
- `Added` : Winampの `filetime` または `dateadded` をFILETIME（Windows形式）に変換してセット
  - どちらもなければ現在時刻
- `LastPlayed` : Winampの `lastplay` をFILETIMEに変換してセット
  - なければ、playcount>0の場合は現在時刻
- `FirstPlayed` : playcount>0の場合、`Added`と同じ値をセット

# FILETIME変換仕様
- ISO8601日時（例: 2024-03-20T15:53:15Z）を
  - `FILETIME = int((dt - 1970-01-01 UTC).total_seconds() * 10^7) + 116444736000000000`
  - Excelの `= ((A1-DATE(1970,1,1))*86400*10000000+116444736000000000)` と一致
- タイムゾーン指定なし（naive）はUTC扱い

# XML出力仕様
- Entryタグの属性のみ書き換え、Itemタグ等の中身は元XMLのまま維持
  - エンティティ（例: &apos;）や明示的な閉じタグ（</Item>）も保持
- 改行コードはLF、UTF-8で出力

# ログ
- マッチしなかったEntryは `[UNMATCHED]` としてファイル名をログ表示
- 近いファイル名候補（difflibによるfuzzy match）の場合、ログ表示

### その他
- Winamp JSON入力ファイルがJSON配列でない場合はエラー
- foobar XML入力ファイルのルートがPlaybackStatisticsでない場合はエラー
"""

import argparse
import difflib
import json
import os
import re
from datetime import datetime, timezone
from typing import Optional
from xml.etree import ElementTree as ET

# Constants
EPOCH_FILETIME = 116444736000000000  # 1970-01-01 → FILETIME
HUNDREDS_OF_NS = 10 ** 7

ISO_DATETIME_FORMATS = [
    "%Y-%m-%dT%H:%M:%S.%fZ",
    "%Y-%m-%dT%H:%M:%SZ",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d",
]

WINAMP_TO_FOOBAR_RATING = {
    1: 63,
    2: 106,
    3: 149,
    4: 191,
    5: 234,
}


def dt_to_filetime(dt: datetime) -> str:
    """
    datetimeをWindows FILETIME形式に変換する。

    引数:
        dt: 変換するdatetime（naiveはUTC扱い）

    戻り値:
        FILETIME文字列（1601-01-01から100ナノ秒単位）
    """
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)

    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    delta = dt - epoch
    ts = delta.total_seconds()
    ft = int(ts * HUNDREDS_OF_NS) + EPOCH_FILETIME
    return str(ft)


def iso_to_filetime(iso_str: str) -> Optional[str]:
    """
    ISO形式の日時文字列をFILETIMEに変換する。

    引数:
        iso_str: ISO形式の日時文字列

    戻り値:
        FILETIME文字列（変換失敗時はNone）
    """
    if not iso_str:
        return None
    iso_str = iso_str.strip()

    for fmt in ISO_DATETIME_FORMATS:
        try:
            dt = datetime.strptime(iso_str, fmt)
            return dt_to_filetime(dt)
        except ValueError:
            continue
    return None


def parse_iso_dt(iso_str: str) -> Optional[datetime]:
    """
    ISO形式の日時文字列をdatetimeオブジェクトに変換する。

    引数:
        iso_str: ISO形式の日時文字列

    戻り値:
        変換したdatetimeオブジェクト。失敗時はNone。
    """
    if not iso_str:
        return None
    iso_str = iso_str.strip()

    for fmt in ISO_DATETIME_FORMATS:
        try:
            return datetime.strptime(iso_str, fmt)
        except ValueError:
            continue
    return None


def now_filetime() -> str:
    """
    現在のUTC時刻をFILETIME形式で取得する。

    戻り値:
        現在時刻のFILETIME文字列
    """
    return dt_to_filetime(datetime.now(timezone.utc))


def load_winamp_json(path: str) -> list[dict]:
    """
    WinampデータベースのJSONファイルを読み込む。

    引数:
        path: winamp-maindat.jsonのパス

    戻り値:
        トラックレコードのリスト

    例外:
        ValueError: JSONが配列でない場合
    """
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise ValueError("winamp JSON は配列を想定しています")
    return data


def load_foobar_xml(path: str) -> tuple[ET.ElementTree, ET.Element, dict[str, str], str]:
    """
    foobar2000のPlaybackStatistics XMLを読み込み、元の<Item>タグ部分を抽出する。

    引数:
        path: foobar_playback_stat.xmlのパス

    戻り値:
        (tree, root, orig_item_map, raw_text) のタプル
        - tree: ElementTreeオブジェクト
        - root: ルート要素
        - orig_item_map: {entry_id: 元の<Item>テキスト}（エスケープ維持用）
        - raw_text: 元のXMLテキスト

    例外:
        ValueError: ルート要素がPlaybackStatisticsでない場合
    """
    with open(path, "r", encoding="utf-8") as f:
        raw = f.read()

    orig_item_map: dict[str, str] = {}
    entry_re = re.compile(
        r'(<Entry\b[^>]*\bID="(?P<id>[^"]+)"[^>]*>)(?P<body>.*?)(</Entry>)', re.DOTALL)
    item_re = re.compile(r'(<Item\b[^>]*?(?:/>|>.*?</Item>))', re.DOTALL)

    for m in entry_re.finditer(raw):
        eid = m.group('id')
        body = m.group('body')
        im = item_re.search(body)
        if im:
            orig_item_map[eid] = im.group(1)

    tree = ET.parse(path)
    root = tree.getroot()
    if root.tag.lower() != "playbackstatistics":
        raise ValueError("指定ファイルは PlaybackStatistics ではありません")
    return tree, root, orig_item_map, raw


def convert_winamp_rating_to_foobar(rating_val) -> Optional[str]:
    """
    Winampのrating値（0-5）をfoobar2000のRating値（0-255）に変換する。

    引数:
        rating_val: Winampのrating値（数値または文字列）

    戻り値:
        foobar用Rating文字列（0や不正値はNone）

    対応表:
        0 => None（出力しない）
        1 => "63"
        2 => "106"
        3 => "149"
        4 => "191"
        5 => "234"
    """
    if rating_val is None:
        return None
    try:
        r = float(rating_val)
    except (ValueError, TypeError):
        return None

    try:
        ri = int(round(r))
    except Exception:
        return None

    if ri <= 0:
        return None
    return str(WINAMP_TO_FOOBAR_RATING.get(ri)) if ri in WINAMP_TO_FOOBAR_RATING else None


def _get_playcount_int(record: dict) -> int:
    """
    Winampレコードからplaycountを安全に整数として取得する。

    引数:
        record: Winampトラックレコード

    戻り値:
        playcountの整数値（無効または未設定時は0）
    """
    try:
        return int(record.get("playcount") or 0)
    except (TypeError, ValueError):
        return 0


def choose_better_record(a: dict, b: dict) -> dict:
    """
    同じbasenameを持つ複数のトラックがある場合に、どちらを優先するか選択する。

    優先順位:
        1. lastplayが新しい方
        2. lastplayが同じか両方無い場合はplaycountが多い方
        3. それでも同じならaを返す

    引数:
        a: 1つ目のトラックレコード
        b: 2つ目のトラックレコード

    戻り値:
        優先されるレコード
    """
    a_lp = parse_iso_dt(a.get("lastplay", "") or "")
    b_lp = parse_iso_dt(b.get("lastplay", "") or "")

    if a_lp and b_lp:
        return a if a_lp > b_lp else b
    elif a_lp and not b_lp:
        return a
    elif b_lp and not a_lp:
        return b

    a_pc = _get_playcount_int(a)
    b_pc = _get_playcount_int(b)

    return a if a_pc >= b_pc else b


def build_winamp_index_by_basename(winamp_rows: list[dict]) -> dict[str, dict]:
    """
    Winampレコードを小文字のbasenameでインデックス化する。

    同じbasenameが複数ある場合はchoose_better_recordでどちらを残すか決定する。

    引数:
        winamp_rows: Winampトラックレコードのリスト

    戻り値:
        {basename_lower: 最良レコード} の辞書
    """
    index: dict[str, dict] = {}
    for row in winamp_rows:
        fn = row.get("filename")
        if not fn:
            continue
        base = os.path.basename(fn)
        if not base:
            continue
        key = base.lower()
        if key in index:
            index[key] = choose_better_record(index[key], row)
        else:
            index[key] = row
    return index


def get_foobar_entry_basename(e: ET.Element) -> Optional[str]:
    """
    foobar Entry要素から小文字のbasename（ファイル名）を抽出する。

    引数:
        e: EntryのXML要素

    戻り値:
        小文字のbasename。パスが取得できない場合はNone
    """
    for child in e:
        tag_lower = child.tag.lower()
        if tag_lower == "item":
            p = child.get("Path") or child.get("path")
            if p:
                return os.path.basename(p).lower()
        elif tag_lower in ("filename", "file", "path", "location"):
            p = (child.text or "").strip()
            if p:
                return os.path.basename(p).lower()

    for attr in ("Path", "path", "Filename", "filename", "File", "file"):
        v = e.get(attr)
        if v:
            return os.path.basename(v).lower()

    return None


def _print_unmatched_entry(entry: ET.Element, base: Optional[str]) -> None:
    """
    マッチしなかったEntryの診断情報を標準出力。

    引数:
        entry: Entry要素
        base: basename（取得できなければNone）
    """
    if not base:
        try:
            entry_str = ET.tostring(entry, encoding='unicode')
        except Exception:
            entry_str = str(entry)
        print("[UNMATCHED] could not determine basename for Entry:")
        print(entry_str)
    else:
        print(f"[UNMATCHED] basename not found in Winamp index: '{base}'")


def _print_close_matches(base: str, winamp_index: dict[str, dict]) -> None:
    """
    fuzzyマッチで近いbasename候補の診断情報を標準出力。

    引数:
        base: マッチ対象のbasename
        winamp_index: Winampのbasenameインデックス
    """
    try:
        candidates = difflib.get_close_matches(
            base, list(winamp_index.keys()), n=5, cutoff=0.6)
    except Exception:
        candidates = []

    if candidates:
        print("  close matches:")
        for c in candidates:
            print(f"    {c}")
    else:
        print("  no close matches found")


def _update_entry_attributes(entry: ET.Element, winamp_record: dict) -> None:
    """
    Winampレコードの内容でEntry要素の属性を更新する。

    引数:
        entry: 更新対象のEntry XML要素
        winamp_record: Winampトラックレコード
    """
    playcount_int = _get_playcount_int(winamp_record)
    entry.set("Count", str(playcount_int))

    fb_rating = convert_winamp_rating_to_foobar(winamp_record.get("rating"))
    if fb_rating is not None:
        entry.set("Rating", fb_rating)

    added_ft = (
        iso_to_filetime(winamp_record.get("filetime")
                        or winamp_record.get("dateadded") or "")
        or now_filetime()
    )
    entry.set("Added", added_ft)

    last_ft = iso_to_filetime(winamp_record.get("lastplay") or "")
    if last_ft:
        entry.set("LastPlayed", last_ft)
    else:
        if playcount_int > 0:
            entry.set("LastPlayed", now_filetime())

    if playcount_int > 0:
        entry.set("FirstPlayed", entry.get("Added", now_filetime()))


def merge_by_basename(winamp_rows: list[dict], base_root: ET.Element) -> None:
    """
    Winampデータをbasenameマッチでfoobar Entry要素にマージする。

    Entry属性（Count, Rating, Added, LastPlayed, FirstPlayed）をその場で更新。
    マッチしなかったEntryは診断情報を標準出力。

    引数:
        winamp_rows: Winampトラックレコードのリスト
        base_root: foobar XMLのルート要素
    """
    winamp_index = build_winamp_index_by_basename(winamp_rows)
    matched = 0
    unmatched = 0

    for entry in base_root.findall("./Entry"):
        base = get_foobar_entry_basename(entry)
        if not base:
            unmatched += 1
            _print_unmatched_entry(entry, base)
            continue

        w = winamp_index.get(base)
        if not w:
            unmatched += 1
            _print_unmatched_entry(entry, base)
            _print_close_matches(base, winamp_index)
            continue

        _update_entry_attributes(entry, w)
        matched += 1

    print(f"basename でマッチした件数: {matched}")
    print(f"basename でマッチしなかった件数: {unmatched}")


def _build_entry_opening_tag(entry: ET.Element) -> str:
    """
    Entry要素の属性を反映したEntryタグの開始タグ文字列を生成する。

    引数:
        entry: Entry要素

    戻り値:
        例: '<Entry ID="..." Count="..." ...>' のような開始タグ文字列
    """
    eid = entry.get('ID')
    if not eid:
        return ""

    parts = [f'ID="{eid}"']
    for k, v in entry.items():
        if k == 'ID':
            continue
        parts.append(f'{k}="{v}"')

    return '<Entry ' + ' '.join(parts) + '>'


def _replace_entry_tags_in_text(text: str, root: ET.Element) -> str:
    """
    元のXMLテキスト中のEntry開始タグを、更新後の属性で置換する。

    <Item>要素のテキストはそのまま維持し、Entry属性のみElementTreeの内容で更新する。

    引数:
        text: 元のXMLテキスト
        root: 属性が更新されたルート要素

    戻り値:
        Entryタグが置換されたXMLテキスト
    """
    for entry in root.findall('./Entry'):
        eid = entry.get('ID')
        if not eid:
            continue

        new_open = _build_entry_opening_tag(entry)
        if not new_open:
            continue

        pat = re.compile(
            r'(<Entry\b[^>]*\bID="' + re.escape(eid) + r'"[^>]*>)', re.DOTALL)
        (text, nsub) = pat.subn(new_open, text, count=1)
        if nsub == 0:
            print(f"warning: failed to replace opening tag for Entry ID={eid}")

    return text


def main():
    """Main entry point for Winamp to foobar2000 conversion."""
    ap = argparse.ArgumentParser(
        description="Winamp JSON → foobar XML (basenameマッチ)")
    ap.add_argument("--winamp-json", required=True, help="winamp-maindat.json")
    ap.add_argument("--xml-base", required=True,
                    help="foobar_playback_stat.xml")
    ap.add_argument("--out", required=True,
                    help="出力 foobar_playback_stat_winamp.xml")
    args = ap.parse_args()

    winamp_rows = load_winamp_json(args.winamp_json)
    tree, root, orig_item_map, raw_text = load_foobar_xml(args.xml_base)

    merge_by_basename(winamp_rows, root)

    print(f"writing output XML...")

    text = _replace_entry_tags_in_text(raw_text, root)
    text = text.replace('\r\n', '\n')

    with open(args.out, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)

    print(f"written: {args.out}")


if __name__ == "__main__":
    main()
