/**
 * Stage 17 Wave 2.3 — 前端 Content-Disposition 解析函数直接单测。
 *
 * 关键约束：
 *   - 直接 import 并调用真实的 parseContentDisposition（来自 src/lib/api.ts）。
 *   - 不复制任何解析实现、不 mock、不用 Python 替代。
 *   - 仅用 Node 22 内置 node:test / node:assert，零新增 npm 依赖。
 *
 * 预期值依据真实实现（api.ts 中 parseContentDisposition + sanitizeFilename）逐项推导：
 *   1) 优先 filename*（RFC 5987），跳过 charset'lang' 前缀后 decodeURIComponent，
 *      解码/清洗后非空即返回；解码抛错则 catch 后回退普通 filename。
 *   2) 其次普通 filename，经 sanitizeFilename 清洗。
 *   3) 都不可用返回入参 fallback。
 *   4) sanitizeFilename：去首尾引号 → 按 / 或 \ 取最后一段 → 删除 0x00-0x1f 控制符 → trim。
 */
import { test } from "node:test";
import assert from "node:assert/strict";

import { parseContentDisposition } from "../api";

const FALLBACK = "fallback-report.csv";
// 0x00-0x1f 中的可打印/常用控制符，用于安全断言（DEL 0x7f 不在清理范围内，不在此处断言）。
const DANGEROUS_CONTROL = /[\x00-\x1f]/;

test("T1 filename* 优先于普通 filename，解码中文且不返回普通 filename", () => {
  const header = "attachment; filename=\"report.md\"; filename*=UTF-8''report-%E4%B8%AD%E6%96%87.md";
  const actual = parseContentDisposition(header, FALLBACK);
  assert.equal(actual, "report-中文.md");
  assert.notEqual(actual, "report.md");
});

test("T2 纯 UTF-8 filename* 解码中文（.csv）", () => {
  const header = "attachment; filename*=UTF-8''%E6%B5%8B%E8%AF%95%E6%8A%A5%E5%91%8A.csv";
  assert.equal(parseContentDisposition(header, FALLBACK), "测试报告.csv");
});

test("T3 无 filename* 时兼容普通 filename", () => {
  const header = "attachment; filename=\"report.csv\"";
  assert.equal(parseContentDisposition(header, FALLBACK), "report.csv");
});

test("T4 仅有 attachment 或 null 入参时返回 fallback，且不抛异常", () => {
  assert.equal(parseContentDisposition("attachment", FALLBACK), FALLBACK);
  // 真实签名第一参为 string | null
  assert.equal(parseContentDisposition(null, FALLBACK), FALLBACK);
});

test("T5 普通 filename 与 filename* 同时存在时合法 filename* 优先", () => {
  const header = "attachment; filename=\"old-report.csv\"; filename*=UTF-8''new-report-%E4%B8%AD%E6%96%87.csv";
  const actual = parseContentDisposition(header, FALLBACK);
  assert.equal(actual, "new-report-中文.csv");
  assert.notEqual(actual, "old-report.csv");
});

test("T6 filename* 含非法百分号编码时不崩溃，安全回退到普通 filename", () => {
  // %ZZ 不是合法百分号编码，decodeURIComponent 抛 URIError，被实现内 catch，
  // 随后回退普通 filename。断言不产生未捕获异常，并记录真实返回值。
  const header = "attachment; filename=\"safe-report.csv\"; filename*=UTF-8''report-%ZZ.csv";
  let actual: string;
  assert.doesNotThrow(() => {
    actual = parseContentDisposition(header, FALLBACK);
  });
  assert.equal(actual!, "safe-report.csv");
});

test("T7 路径穿越与路径分隔符被清理，返回值不含 / 或反斜杠", () => {
  const cases: Array<[string, string]> = [
    ["attachment; filename=\"../report.csv\"", "report.csv"],
    ["attachment; filename=\"..\\report.csv\"", "report.csv"],
    ["attachment; filename=\"folder/report.csv\"", "report.csv"],
    ["attachment; filename=\"folder\\report.csv\"", "report.csv"],
  ];
  for (const [header, expected] of cases) {
    const actual = parseContentDisposition(header, FALLBACK);
    assert.equal(actual, expected, `header=${header}`);
    assert.equal(actual.includes("/"), false);
    assert.equal(actual.includes("\\"), false);
  }
});

test("T8 危险控制字符（CR/LF/TAB/NUL 等）被清理，不产生头注入且不抛异常", () => {
  const headers = [
    "attachment; filename=\"re\rport.csv\"",
    "attachment; filename=\"re\nport.csv\"",
    "attachment; filename=\"re\r\nport.csv\"",
    "attachment; filename=\"re\tport.csv\"",
    "attachment; filename=\"re\u0000port.csv\"",
    // 头注入形态：CRLF 后追加新头，控制符须被整体删除
    "attachment; filename=\"a.csv\r\nSet-Cookie: evil=1\"",
  ];
  for (const header of headers) {
    let actual = "";
    assert.doesNotThrow(() => {
      actual = parseContentDisposition(header, FALLBACK);
    });
    // 安全判据：头注入依赖的 CR/LF 及全部 0x00-0x1f 控制符必须被删除。
    // 注意：函数契约只清理控制符，不做关键词过滤，因此 "Set-Cookie" 作为普通
    // 文本可能保留（实测返回 "a.csvSet-Cookie: evil=1"）；换行已不存在即无法形成新响应头。
    assert.equal(DANGEROUS_CONTROL.test(actual), false, `未清理干净: ${JSON.stringify(actual)}`);
    assert.equal(actual.includes("\r"), false);
    assert.equal(actual.includes("\n"), false);
  }
});

test("T9 RFC 5987 的 charset 与 language 前缀被正确跳过（含/不含 language）", () => {
  const noLang = "attachment; filename*=UTF-8''%E6%B5%8B%E8%AF%95.csv";
  const withLang = "attachment; filename*=UTF-8'zh-CN'%E6%B5%8B%E8%AF%95.csv";
  assert.equal(parseContentDisposition(noLang, FALLBACK), "测试.csv");
  assert.equal(parseContentDisposition(withLang, FALLBACK), "测试.csv");
});

test("T10 异常输入与空值边界：不抛异常，按 fallback 机制处理且结果安全", () => {
  // 1) null
  assert.equal(parseContentDisposition(null, FALLBACK), FALLBACK);

  // 2) 空字符串：!disposition 为真，直接 fallback
  assert.equal(parseContentDisposition("", FALLBACK), FALLBACK);

  // 3) 不含 filename 的普通字符串
  assert.equal(parseContentDisposition("inline", FALLBACK), FALLBACK);

  // 4) 缺闭合引号的普通 filename：正则取到行尾，sanitize 去未配对引号
  assert.equal(
    parseContentDisposition("attachment; filename=\"broken.csv", FALLBACK),
    "broken.csv",
  );

  // 5) 畸形 filename*（无 charset'lang' 前缀、无引号，且为合法百分号序列）：
  //    indexOf("'") < 0 → 直接对整串 decodeURIComponent
  assert.equal(
    parseContentDisposition("attachment; filename*=%E6%B5%8B.csv", FALLBACK),
    "测.csv",
  );

  // 6) 空的 filename*（带空引号）：解码/清洗后为空串，落到普通 filename
  assert.equal(
    parseContentDisposition("attachment; filename=\"plain.csv\"; filename*=\"\"", FALLBACK),
    "plain.csv",
  );

  // 7) 畸形 filename* 且非法编码，同时无普通 filename：回退 fallback
  assert.equal(
    parseContentDisposition("attachment; filename*=UTF-8''bad-%GG.csv", FALLBACK),
    FALLBACK,
  );

  // 8) filename* 与普通 filename 均缺失（只有 disposition 类型）
  assert.equal(parseContentDisposition("attachment;", FALLBACK), FALLBACK);

  // 9) 普通 filename 为空值：清洗后为空，最终 fallback
  assert.equal(parseContentDisposition("attachment; filename=", FALLBACK), FALLBACK);

  // 安全回归：所有返回值都不应包含路径分隔符或危险控制符
  const boundaryInputs = [
    null,
    "",
    "inline",
    "attachment; filename=\"broken.csv",
    "attachment; filename*=%E6%B5%8B.csv",
    "attachment; filename=\"plain.csv\"; filename*=\"\"",
    "attachment; filename*=UTF-8''bad-%GG.csv",
    "attachment;",
    "attachment; filename=",
  ];
  for (const input of boundaryInputs) {
    const out = parseContentDisposition(input, FALLBACK);
    assert.equal(out.includes("/"), false);
    assert.equal(out.includes("\\"), false);
    assert.equal(DANGEROUS_CONTROL.test(out), false);
  }
});

// 说明：真实函数签名为 (disposition: string | null, fallback: string)，undefined
// 不在允许的入参类型内，故按 TypeScript 类型约定不构造 undefined 用例（避免用 as 绕过类型）。
