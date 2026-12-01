import test from 'node:test';
import assert from 'node:assert/strict';
import { ApiRequestError, formulateProblem, formulationToFormState } from '../src/services/api.js';

const success = {
  status: 'success', variables: ['mochilas', 'carteras'], direction: 'max',
  objective: ['1/3', '-2.50'],
  constraints: [{ coefficients: ['0', '-7/2'], sense: '<=', rhs: '80' }],
  warnings: [], message: null,
};

function mockFetch(response) {
  globalThis.fetch = async (url, options) => {
    assert.equal(url, '/api/formulate');
    assert.equal(options.method, 'POST');
    assert.deepEqual(JSON.parse(options.body), { text: 'texto' });
    return response;
  };
}

test('formulateProblem valida localmente y no llama la red', async () => {
  let calls = 0;
  globalThis.fetch = async () => { calls += 1; };
  for (const value of [null, 4, '', '   ', 'x'.repeat(10001)]) {
    await assert.rejects(formulateProblem(value), (error) => error instanceof ApiRequestError && error.code === 'invalid_input');
  }
  assert.equal(calls, 0);
});

test('formulateProblem conserva respuestas y racionales en los cuatro estados', async () => {
  for (const status of ['success', 'incomplete', 'ambiguous', 'unsupported']) {
    const payload = status === 'success' ? success : {
      status, variables: [], direction: null, objective: [], constraints: [], warnings: [], message: 'Falta información.',
    };
    mockFetch(new Response(JSON.stringify(payload), { status: 200, headers: { 'Content-Type': 'application/json' } }));
    const result = await formulateProblem('texto');
    assert.equal(result.status, status);
    if (status === 'success') assert.equal(result.objective[0], '1/3');
  }
});

test('formulateProblem expone detail, status y Retry-After', async () => {
  mockFetch(new Response(JSON.stringify({ detail: 'Cuota agotada.' }), { status: 429, headers: { 'Retry-After': '7' } }));
  await assert.rejects(formulateProblem('texto'), (error) => {
    assert.equal(error.message, 'Cuota agotada.');
    assert.equal(error.status, 429);
    assert.equal(error.retryAfter, '7');
    return true;
  });
});

test('formulateProblem controla red, cancelación y JSON inválido', async () => {
  globalThis.fetch = async () => { throw new TypeError('offline'); };
  await assert.rejects(formulateProblem('texto'), (error) => error.code === 'network_error');
  globalThis.fetch = async () => { throw Object.assign(new Error('cancelled'), { name: 'AbortError' }); };
  await assert.rejects(formulateProblem('texto'), (error) => error.code === 'aborted');
  mockFetch(new Response('{', { status: 200 }));
  await assert.rejects(formulateProblem('texto'), (error) => error.code === 'invalid_json');
});

test('formulationToFormState convierte denso a disperso sin perder strings', () => {
  const state = formulationToFormState(success);
  assert.deepEqual(state.objectiveTerms, [{ varIndex: 0, coefficient: '1/3' }, { varIndex: 1, coefficient: '-2.50' }]);
  assert.deepEqual(state.constraints[0].terms, [{ varIndex: 1, coefficient: '-7/2' }]);
  assert.equal(state.constraints[0].rhs, '80');
  assert.equal(formulationToFormState({ status: 'ambiguous' }), null);
});
