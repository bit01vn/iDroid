// SPDX-License-Identifier: GPL-3.0-or-later
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

async function main() {
  const elements = new Map();
  const element = id => {
    if (!elements.has(id)) elements.set(id, {value:'linux', addEventListener(){}});
    return elements.get(id);
  };
  let network = {state:'routed', transport:'ethernet', interface:'eth0', resolver_configured:true};
  const context = vm.createContext({document:{getElementById:element}, setTimeout(){},
    boundedFetch:async route => route === '/api/network' ? network : {source:'off',state:'off'}});
  const html = fs.readFileSync(path.join(__dirname,'../docker/idroid_web_panel/page.html'),'utf8');
  const scripts = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)];
  vm.runInContext(scripts[1][1],context);
  await new Promise(resolve=>setImmediate(resolve));
  assert.match(element('network-message').textContent,/Ethernet.*IPv4 route available/);
  assert.doesNotMatch(element('network-message').textContent,/Wi-Fi/);
  network = {...network,transport:'wifi',interface:'wlan0'};
  await vm.runInContext('pollNetwork()',context);
  assert.match(element('network-message').textContent,/Wi-Fi.*wlan0/);
  network = {...network,transport:'vpn',interface:'tun0'};
  await vm.runInContext('pollNetwork()',context);
  assert.match(element('network-message').textContent,/VPN/);
  network = {state:'offline',transport:'none'};
  await vm.runInContext('pollNetwork()',context);
  assert.match(element('network-message').textContent,/no active IPv4 route/);
  assert.doesNotMatch(element('network-message').textContent,/Wi-Fi|Ethernet|VPN/);
  console.log('WEB_PANEL_NETWORK_OK');
}
main().catch(error=>{console.error(error);process.exitCode=1;});
