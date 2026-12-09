import { test } from '@e2e-dev/web';
import { expect } from 'e2e';
import { writeFileSync } from 'node:fs';

test('source-bound replay transport, seeking, reopen and narrow layout', async ({app, screen, browser}) => {
  await app.open('/');
  await expect(browser).toHaveTitle('Tub Flight replay');
  await expect.poll(() => browser.evaluate(() => (document.querySelector('video') as HTMLVideoElement).readyState)).toBeGreaterThan(0);
  expect(await browser.evaluate(() => (document.querySelector('video') as HTMLVideoElement).paused)).toBe(true);
  await browser.locator('#replay-play').tap();
  await expect.poll(() => browser.evaluate(() => (document.querySelector('video') as HTMLVideoElement).currentTime)).toBeGreaterThan(.25);
  await browser.locator('#replay-pause').tap();
  expect(await browser.evaluate(() => (document.querySelector('video') as HTMLVideoElement).paused)).toBe(true);
  const paused = await browser.evaluate(() => new Promise<number[]>(resolve => {
    const v=document.querySelector('video') as HTMLVideoElement, start=v.currentTime;
    let frames=0; const sample=()=>++frames<12 ? requestAnimationFrame(sample) : resolve([start,v.currentTime]);
    requestAnimationFrame(sample);
  }));
  expect(paused[0]).toBe(paused[1]);
  const beforeSeek = await browser.evaluate(() => { const v=document.querySelector('video') as HTMLVideoElement; return {time:v.currentTime,duration:v.duration,ready:v.readyState,seekable:Array.from({length:v.seekable.length},(_,i)=>[v.seekable.start(i),v.seekable.end(i)]),buffered:Array.from({length:v.buffered.length},(_,i)=>[v.buffered.start(i),v.buffered.end(i)])}; });
  await browser.locator('#replay-seek').tap();
  await browser.keyboard.press('End');
  const afterSeek = await browser.evaluate(() => { const v=document.querySelector('video') as HTMLVideoElement;return {time:v.currentTime,seeking:v.seeking,seekValue:(document.querySelector('#replay-seek') as HTMLInputElement).value,seekable:Array.from({length:v.seekable.length},(_,i)=>[v.seekable.start(i),v.seekable.end(i)]),buffered:Array.from({length:v.buffered.length},(_,i)=>[v.buffered.start(i),v.buffered.end(i)])}; });
  writeFileSync('C:/hive-work/cmp/build/engine-20261204/cohesive/p07-seek-diagnostic.json',JSON.stringify({at:new Date().toISOString(),beforeSeek,afterSeek},null,2));
  await expect.poll(() => browser.evaluate(() => (document.querySelector('video') as HTMLVideoElement).currentTime)).toBeGreaterThan(4.8);
  await app.screenshot('replay-end-frame');
  await browser.locator('#replay-restart').tap();
  expect(await browser.evaluate(() => ({time:(document.querySelector('video') as HTMLVideoElement).currentTime,paused:(document.querySelector('video') as HTMLVideoElement).paused}))).toEqual({time:0,paused:true});
  await browser.reload();
  await expect(browser.locator('#replay-play')).toBeVisible();
  expect(await browser.evaluate(() => (document.querySelector('video') as HTMLVideoElement).paused)).toBe(true);
  await browser.setViewport({width:360,height:800});
  expect(await browser.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await app.screenshot('reopened-narrow-review');
  await screen.getByRole('link','Editable replay').tap();
  await expect.poll(() => browser.evaluate(() => document.querySelectorAll('canvas').length)).toBeGreaterThan(0);
  await app.screenshot('native-editable-replay');
});
