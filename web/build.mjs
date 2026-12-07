import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import esbuild from 'esbuild';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const templatePath = path.join(__dirname, 'src', 'template.html');
const cssPath = path.join(__dirname, 'src', 'styles.css');
const entryPath = path.join(__dirname, 'src', 'main.ts');
const outPath = path.resolve(__dirname, '..', 'plugin', 'ui', 'app.html');

const template = fs.readFileSync(templatePath, 'utf8');
const css = fs.readFileSync(cssPath, 'utf8');

const built = await esbuild.build({
  entryPoints: [entryPath],
  bundle: true,
  minify: true,
  format: 'iife',
  target: ['es2022'],
  write: false
});

const js = built.outputFiles[0].text;
// 防止内联脚本/样式意外闭合标签
const safeCss = css.replace(/<\/style>/gi, '<\\/style>');
const safeJs = js.replace(/<\/script>/gi, '<\\/script>');

const html = template
  .replace('/*__INLINE_STYLES__*/', () => safeCss)
  .replace('/*__INLINE_SCRIPT__*/', () => safeJs);

fs.mkdirSync(path.dirname(outPath), { recursive: true });
fs.writeFileSync(outPath, html, 'utf8');

const sizeKb = (Buffer.byteLength(html, 'utf8') / 1024).toFixed(1);
console.log(`Built ${outPath} (${sizeKb} KB)`);
