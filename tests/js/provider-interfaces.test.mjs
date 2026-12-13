/* The pure helpers of the "Interfaces" section of the provider dialog (static/js/agents/provider-interfaces.js, ADR-184): the address
 * offered for the second interface, the request the fields make, what a provider shows in the fields and which addresses are http. */
import assert from "node:assert/strict";
import { test } from "node:test";

import {
  MESSAGES,
  fieldsOf,
  interfaceNames,
  interfacesFrom,
  needsHttpConfirmation,
  offeredAddress,
  suggestMessagesAddress,
} from "../../openartifact/static/js/agents/provider-interfaces.js";

test("the address offered for Anthropic Messages is the base address without its trailing /v1", () => {
  assert.equal(suggestMessagesAddress("http://litellm:4000/v1"), "http://litellm:4000");
  assert.equal(suggestMessagesAddress("  https://llm.example/v1/  "), "https://llm.example");
  assert.equal(suggestMessagesAddress("https://llm.example/api/v1"), "https://llm.example/api");
  assert.equal(suggestMessagesAddress("HTTPS://llm.example/V1"), "HTTPS://llm.example");
});

test("an address that does not end in /v1 is offered as it is, and only a path segment is cut", () => {
  assert.equal(suggestMessagesAddress("http://litellm:4000"), "http://litellm:4000");
  assert.equal(suggestMessagesAddress("https://llm.example/v10"), "https://llm.example/v10");
  assert.equal(suggestMessagesAddress("https://llm.example/xv1"), "https://llm.example/xv1");
  assert.equal(suggestMessagesAddress("http://v1"), "http://v1", "a host that is called v1 is not a path");
  assert.equal(suggestMessagesAddress("http://v1/"), "http://v1");
});

test("nothing is offered while the base address is not an http or https address", () => {
  for (const text of ["", "   ", null, undefined, "llm.example/v1", "ftp://llm.example/v1", "not a url"]) {
    assert.equal(suggestMessagesAddress(text), "", String(text));
  }
});

test("the offer is made only while the field does not hold it already", () => {
  assert.equal(offeredAddress("http://litellm:4000/v1", ""), "http://litellm:4000");
  assert.equal(offeredAddress("http://litellm:4000/v1", "http://litellm:4000/"), "", "the same address with a slash is the same");
  assert.equal(offeredAddress("http://litellm:4000/v1", "http://other:9"), "http://litellm:4000", "another address may still be replaced by it");
  assert.equal(offeredAddress("", ""), "");
});

test("the fields make the interfaces of the request: no address, no entry", () => {
  assert.deepEqual(interfacesFrom({ address: "", keyHeader: "x-api-key" }), {});
  assert.deepEqual(interfacesFrom({ address: "   ", keyHeader: "bearer" }), {});
  assert.deepEqual(interfacesFrom({ address: " http://litellm:4000 ", keyHeader: "x-api-key" }), {
    [MESSAGES]: { base_url: "http://litellm:4000", key_header: "x-api-key" },
  });
  assert.deepEqual(interfacesFrom({ address: "http://litellm:4000", keyHeader: "basic" }), {
    anthropic_messages: { base_url: "http://litellm:4000", key_header: "bearer" },
  }, "a key form outside the list is the default one, the server would refuse it");
});

test("a provider shows its stated address and key form in the fields, and nothing for one that states none", () => {
  const stated = { interfaces: { anthropic_messages: { base_url: "https://llm.example", key_header: "x-api-key" } } };
  assert.deepEqual(fieldsOf(stated), { address: "https://llm.example", keyHeader: "x-api-key" });
  assert.deepEqual(fieldsOf({ interfaces: {} }), { address: "", keyHeader: "bearer" });
  assert.deepEqual(fieldsOf({}), { address: "", keyHeader: "bearer" }, "a provider of before the field");
  assert.deepEqual(fieldsOf(null), { address: "", keyHeader: "bearer" }, "a new provider");
  assert.deepEqual(fieldsOf({ interfaces: { anthropic_messages: { base_url: "https://x", key_header: "weird" } } }), {
    address: "https://x",
    keyHeader: "bearer",
  });
});

test("a provider lists its interfaces: its own address always, the stated ones after it", () => {
  assert.deepEqual(interfaceNames({}), ["openai_chat"]);
  assert.deepEqual(interfaceNames({ interfaces: {} }), ["openai_chat"]);
  assert.deepEqual(interfaceNames({ interfaces: { anthropic_messages: { base_url: "https://x" } } }), ["openai_chat", "anthropic_messages"]);
  assert.deepEqual(interfaceNames({ interfaces: { gemini: { base_url: "https://x" } } }), ["openai_chat"], "a name outside the vocabulary is not shown");
});

test("the http confirmation is asked for when any of the two addresses is plain http", () => {
  assert.equal(needsHttpConfirmation("http://litellm:4000/v1", ""), true);
  assert.equal(needsHttpConfirmation("https://llm.example/v1", "http://litellm:4000"), true);
  assert.equal(needsHttpConfirmation("https://llm.example/v1", "https://llm.example"), false);
  assert.equal(needsHttpConfirmation("https://llm.example/v1", ""), false);
  assert.equal(needsHttpConfirmation("", ""), false);
});
