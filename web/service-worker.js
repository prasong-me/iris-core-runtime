const CACHE="iris-mobile-shell-v5";
const SHELL=["./command.html","./command.css","./command.js","./dispatch-readback.js","./manifest.webmanifest","./iris-icon.svg"];
const STATIC=new Set(SHELL.map(asset=>new URL(asset,self.location.href).href));
self.addEventListener("install",event=>event.waitUntil(caches.open(CACHE).then(cache=>cache.addAll(SHELL)).then(()=>self.skipWaiting())));
self.addEventListener("activate",event=>event.waitUntil(caches.keys().then(keys=>Promise.all(keys.filter(key=>key.startsWith("iris-mobile-shell-")&&key!==CACHE).map(key=>caches.delete(key)))).then(()=>self.clients.claim())));
self.addEventListener("fetch",event=>{
  const request=event.request;
  // Only known public static shell assets are cacheable. Authenticated state,
  // MCP, tokens and every other API response bypass CacheStorage.
  if(request.method!=="GET"||request.headers.has("Authorization")||!STATIC.has(request.url))return;
  if(request.mode==="navigate"){
    event.respondWith(fetch(request).then(response=>{
      if(response.ok){const copy=response.clone();caches.open(CACHE).then(cache=>cache.put(request,copy))}
      return response
    }).catch(()=>caches.open(CACHE).then(cache=>cache.match(request))));
    return;
  }
  event.respondWith(caches.open(CACHE).then(cache=>cache.match(request)).then(cached=>cached||fetch(request).then(response=>{
    if(response.ok){const copy=response.clone();caches.open(CACHE).then(cache=>cache.put(request,copy))}
    return response
  })));
});
