// Offline adapter for trusted Vue checkouts. Never run commands from the rollout.
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { createRequire } = require('node:module');
const { repo, component, variants, values } = JSON.parse(fs.readFileSync(0, 'utf8'));
const deps = createRequire(path.join(repo, 'package.json'));
const vue = deps('vue');
const server = deps('vue/server-renderer');
const compiler = deps('vue/compiler-sfc');
const esbuild = deps('esbuild');
const substitutions = new Set();

function load(file) {
  const filename = fs.realpathSync(file);
  if (!filename.startsWith(process.cwd() + path.sep)) throw Error('Outside checkout');
  let source = fs.readFileSync(filename, 'utf8');
  if (filename.endsWith('.vue')) {
    const {descriptor, errors} = compiler.parse(source, {filename});
    if (errors.length) throw errors[0];
    source = compiler.compileScript(descriptor, {
      id: 'offline', inlineTemplate: true, templateOptions: {ssr: true}
    }).content;
  }
  const {code} = esbuild.transformSync(source, {loader: 'ts', format: 'cjs'});
  const module = {exports: {}};
  function localImport(id) {
    if (id === 'vue') return vue;
    if (id === 'vue/server-renderer') return server;
    if (!id.startsWith('.')) throw Error('Unknown dependency');
    if (id.endsWith('/locales/i18n')) {
      substitutions.add('translation-identity');
      return {tr: x => x, titleKey: x => x};
    }
    return load(path.resolve(path.dirname(filename), id + '.ts'));
  }
  vm.runInNewContext(code, {module, exports: module.exports, require: localImport}, {timeout: 1500});
  return module.exports;
}

async function run() {
  const view = load(component).default;
  const rows = [];
  for (const variant of variants) {
    for (const token of values) {
      const value = token === 'undefined' ? undefined : token === 'null' ? null : Number(token);
      const html = await server.renderToString(vue.createSSRApp(view, {value, variant}));
      const match = /^<span\b[^>]*>([^<>]*)<\/span>$/.exec(html);
      rows.push(match ? match[1].trim() : null);
    }
  }
  process.stdout.write(JSON.stringify({node: process.version, vue: vue.version,
    esbuild: esbuild.version, substitutions: [...substitutions], rows}));
}
run().catch(() => {process.exitCode = 1;});
