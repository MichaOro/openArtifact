/* The names of declared values in the browser (validation/names.js, ADR-186): the server's profiles, read from the page's block. */
import assert from "node:assert/strict";
import { test } from "node:test";

const { DEFAULT_PROFILES, forgetProfiles, isName, nameMax, namePattern, profilesOf, validateName } = await import("../../openartifact/static/js/validation/names.js");

test("a name of letters of both cases, digits and underscore is a name", () => {
  for (const value of ["a", "itCount", "iT_C1", "it_C", "_x", "x1", "A", "a".repeat(32)]) {
    assert.equal(validateName("data_name", value), null, value);
    assert.equal(validateName("python_variable", value), null, value);
  }
});

test("another character, a leading digit, nothing and too long are refused for their shape", () => {
  for (const value of ["", "1a", "%", "a$", "a-b", "a b", " a", "a.b", "ä", "a".repeat(33), 7, null]) {
    assert.equal(validateName("data_name", value), "name_format", String(value));
  }
  assert.equal(validateName("python_variable", "a".repeat(64)), null);
  assert.equal(validateName("python_variable", "a".repeat(65)), "name_format");
});

test("a variable of the code is no keyword, no name of the application and no double underscore", () => {
  for (const value of ["class", "None", "context", "result", "__x"]) {
    assert.equal(validateName("python_variable", value), "name_reserved", value);
    assert.equal(isName("data_name", value), true, `${value} is a fine name of a value`);
  }
});

test("the profile tells the length and the shape for a grammar of references", () => {
  forgetProfiles();
  assert.equal(nameMax("data_name"), 32);
  assert.ok(new RegExp(`^\\$\\{input\\.(${namePattern("data_name")})\\}$`).test("${input.itCount}"));
  assert.ok(!new RegExp(`^${namePattern("data_name")}$`).test("it-Count"));
});

test("a block of the page is read, and anything that is no profiles is the default", () => {
  assert.equal(profilesOf("not json"), DEFAULT_PROFILES);
  assert.equal(profilesOf('{"data_name": 3}'), DEFAULT_PROFILES);
  const wider = JSON.stringify({ data_name: { ...DEFAULT_PROFILES.data_name, pattern: "[a-z]{1,3}", max_length: 3 } });
  assert.equal(profilesOf(wider).data_name.max_length, 3);
  assert.equal(profilesOf(wider).python_variable, DEFAULT_PROFILES.python_variable);
});
