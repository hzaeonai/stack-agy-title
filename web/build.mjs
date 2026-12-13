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

const logo = fs.readFileSync(path.resolve(__dirname, '../plugin/assets/logo.svg')).toString('base64');
const js = built.outputFiles[0].text.replace('__TITLE_LOGO_DATA_URI__', 'data:image/svg+xml;base64,' + logo);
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
