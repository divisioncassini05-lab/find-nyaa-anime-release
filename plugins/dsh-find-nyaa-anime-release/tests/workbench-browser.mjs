import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const require = process.env.PLAYWRIGHT_NODE_MODULES
  ? createRequire(path.join(process.env.PLAYWRIGHT_NODE_MODULES, '../package.json')) : createRequire(import.meta.url);
const browser = await require('playwright').chromium.launch({channel:'msedge', headless:true});
try {
  for (const width of [1360,390]) {
    const page = await browser.newPage({viewport:{width,height:920},reducedMotion:'reduce'});
    const errors = [];
    page.on('pageerror', e=>errors.push(e.message));
    await page.route(/^https?:/, route=>route.abort());
    await page.goto(new URL('../.preview/market.html'+(width===390?'?theme=dark':''),import.meta.url).href);
    const group = key=>page.locator('article[data-section="'+key+'"]');
    const title = (key,text)=>group(key).filter({hasText:text});
    const batch = title('tonight','潮间短篇');
    await batch.waitFor();
    assert.equal(await batch.getByRole('radio').count(),2);
    await batch.getByRole('radio').nth(1).check();
    await batch.getByRole('button',{name:'提交下载',exact:true}).click();
    const running=title('active','潮间短篇');
    await running.getByRole('progressbar').waitFor();
    assert.ok(await running.getByRole('radio').nth(1).isChecked());
    const movie=title('tonight','夜航灯塔');
    await movie.getByRole('button',{name:'标为看过',exact:true}).click();
    const archive=page.locator('details.wb-section');
    assert.equal(await archive.getAttribute('open'),null);
    await archive.locator('summary').first().click();
    await title('archive','夜航灯塔').waitFor();
    await archive.locator('summary').first().click();
    const episode=title('tonight','晴空列车');
    await episode.getByRole('button',{name:'已看 E05',exact:true}).click();
    await title('active','晴空列车').waitFor();
    await page.getByRole('tab',{name:/Bangumi 番单/}).click();
    await page.getByRole('heading',{name:/Bangumi 番单/}).waitFor();
    await page.getByRole('tab',{name:/追番收件箱/}).click();
    const scroll=page.locator('.anime-scroll');
    assert.ok(await scroll.evaluate(el=>el.scrollWidth<=el.clientWidth+1),'horizontal overflow');
    await page.reload();
    await title('tonight','潮间短篇').waitFor();
    await page.getByRole('heading',{name:/需要你决定/}).scrollIntoViewIfNeeded();
    await page.screenshot({path:fileURLToPath(new URL('../.preview/workbench-'+width+'.png',import.meta.url))});
    await page.goto(new URL('../.preview/market.html?qb=off',import.meta.url).href);
    const manual=title('tonight','潮间短篇');
    await manual.getByRole('button',{name:'复制磁力',exact:true}).waitFor();
    await manual.getByRole('radio').nth(1).check();
    await manual.getByRole('button',{name:'转待看',exact:true}).click();
    assert.ok(await title('active','潮间短篇').getByRole('radio').nth(1).isChecked());
    assert.deepEqual(errors,[]);
    await page.close();
    console.log('OK',width,'选版、下载、预约电影、归档、单集打卡、番单与布局');
  }
} finally { await browser.close(); }
