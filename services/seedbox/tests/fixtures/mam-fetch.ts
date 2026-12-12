// Install before the pinned Bun application imports fetch. No upstream DNS lookup.
// Keep Mousehole's real request options, timeout, parser, cookie jar and scheduler.
const localFetch = globalThis.fetch;
globalThis.fetch = ((input, init) => {
  const url = new URL(input.toString());
  if (url.hostname !== "t.myanonamouse.net" || url.pathname !== "/json/dynamicSeedbox.php") {
    throw new Error("Unexpected external request in fixture");
  }
  return localFetch("http://tracker.fixture.test:8081/dynamic", init);
}) as typeof fetch;
