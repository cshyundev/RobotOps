// Keep classic scripts for file:// exports, the loopback CSP and offline installs.
import ts from "typescript";
import { readFileSync, writeFileSync } from "node:fs";
import { basename, resolve } from "node:path";
import { fileURLToPath } from "node:url";
process.chdir(fileURLToPath(new URL(".", import.meta.url)));
const checking = process.argv.includes("--check");
const pages = {
  App: "../robotops/web/index.html",
  Audit: "templates/audit.html",
  Search: "templates/search.html",
  Research: "templates/research.html",
};
const tags = Object.entries(pages)
  .map(([name, path]) => {
    const html = readFileSync(path, "utf8");
    const fields = new Map();
    for (const [, tag, id] of html.matchAll(/<(\w+)\b[^>]*?\bid="([\w-]+)"/g)) {
      if (fields.has(id)) throw Error("Duplicate ID " + id + " in " + path);
      fields.set(id, tag);
    }
    const members = [...fields]
      .map(
        ([id, tag]) =>
          "  " + JSON.stringify(id) + ": " + JSON.stringify(tag) + ";",
      )
      .join("\n");
    return "interface " + name + "Tags {\n" + members + "\n}\n";
  })
  .join("");
const declarations = "src/elements.d.ts";
const source = "// Generated from HTML element IDs by build.mjs.\n" + tags;
if (checking) {
  if (readFileSync(declarations, "utf8") !== source)
    throw Error("Regenerate HTML bindings with npm run build");
} else writeFileSync(declarations, source);
const config = ts.readConfigFile("tsconfig.json", ts.sys.readFile);
if (config.error) throw Error(String(config.error.messageText));
const parsed = ts.parseJsonConfigFileContent(
  config.config,
  ts.sys,
  process.cwd(),
);
const program = ts.createProgram(parsed.fileNames, parsed.options);
const outputs = new Map();
const web = "../robotops/web/";
const reports = {
  audit: web + "audit.html",
  search: web + "search.html",
  research: web + "research.html",
  example: "../examples/frustum.html",
};
const emitted = program.emit(undefined, (path, js) => {
  const name = basename(path, ".js");
  const banner =
    "// Generated from frontend/src/" +
    name +
    ".ts. Run npm run build in frontend.\n";
  if (name in reports) {
    const template = readFileSync("templates/" + name + ".html", "utf8");
    if (template.split("<!-- SCRIPT -->").length !== 2 || /<\/script/i.test(js))
      throw Error(name);
    const code = name === "audit" ? js.replaceAll("$", () => "$$") : js;
    outputs.set(
      reports[name],
      template.replace(
        "<!-- SCRIPT -->",
        () => "<script>\n" + banner + code + "</script>",
      ),
    );
  } else if (name === "comparison") {
    outputs.set(
      "../robotops/_comparison_script.py",
      '"""Generated from frontend/src/comparison.ts."""\n\nSCRIPT = ' +
        JSON.stringify(js) +
        "\n",
    );
  } else outputs.set(web + name + ".js", banner + js);
});
const errors = [
  ...parsed.errors,
  ...ts.getPreEmitDiagnostics(program),
  ...emitted.diagnostics,
];
if (errors.length || emitted.emitSkipped) {
  console.error(
    ts.formatDiagnostics(ts.sortAndDeduplicateDiagnostics(errors), {
      getCurrentDirectory: process.cwd,
      getCanonicalFileName: (x) => x,
      getNewLine: () => "\n",
    }),
  );
  process.exit(1);
}
for (const name of [
  "app",
  "review",
  "region",
  "frustum",
  "projection",
  ...Object.keys(reports),
  "comparison",
]) {
  if (!parsed.fileNames.includes(resolve("src", name + ".ts")))
    throw Error("Missing script " + name);
}
for (const [path, data] of outputs) {
  if (checking) {
    if (readFileSync(resolve(path), "utf8") !== data) {
      console.error("Out of date:", path);
      process.exitCode = 1;
    }
  } else writeFileSync(resolve(path), data);
}
console.log(outputs.size, "frontend assets");
