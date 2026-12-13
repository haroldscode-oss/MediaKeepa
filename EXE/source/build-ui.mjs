// Use the shared tool shell, with the desktop comparison page and local assets.
import { realpathSync, existsSync, readFileSync } from "node:fs"
import path from "node:path"
import { build, normalizePath } from "../../spark-template/node_modules/vite/dist/node/index.js"

const source = import.meta.dirname
const project = path.resolve(source, "../..")
const web = path.join(project, "spark-template")
const cache = realpathSync(path.join(project, ".runtime/exe-build"))
const stage = realpathSync(process.argv[2])
if (!/^stage-[a-f0-9]{32}\/App$/.test(normalizePath(path.relative(cache, stage)))) {
  throw new Error("Expected an isolated desktop staging folder")
}
let outDir = stage
for (const name of ["spark-template", "dist"]) {
  outDir = path.join(outDir, name)
  if (existsSync(outDir) && realpathSync(outDir) !== outDir) throw new Error("Unexpected linked output folder")
}

process.chdir(web)
// The shared Spark plugin sets build.outDir from OUTPUT_DIR. Refuse any
// redirected output before Vite gets a chance to empty an existing directory.
process.env.OUTPUT_DIR = outDir
delete process.env.PROJECT_ROOT
for (const key of Object.keys(process.env)) {
  if (key.startsWith("VITE_")) delete process.env[key]
}
const page = normalizePath(path.join(source, "BackgroundRemoverPage.tsx"))
await build({
  root: web,
  envFile: false,
  resolve: {
    alias: [{ find: /^@\/pages\/BackgroundRemoverPage$/, replacement: page }],
    dedupe: ["react", "react-dom", "@phosphor-icons/react", "sonner"],
  },
  plugins: [{
    name: "mediakeepa-desktop",
    configResolved(config) {
      if (path.resolve(config.root, config.build.outDir) !== outDir) {
        throw new Error("Refusing to write outside the desktop stage")
      }
    },
    transformIndexHtml: {
      order: "pre",
      handler: html => html.replace(/<link\b[^>]*href="https:\/\/fonts\.(googleapis|gstatic)\.com[^>]*>/gi, ""),
    },
    generateBundle() {
      if (!this.getModuleInfo(page)) throw new Error("Desktop background remover page was not included")
      this.emitFile({
        type: "asset",
        fileName: "assets/Inter-OFL.txt",
        source: readFileSync(path.join(source, "inter/OFL.txt")),
      })
    },
  }],
  build: { outDir, emptyOutDir: true, sourcemap: false },
})
