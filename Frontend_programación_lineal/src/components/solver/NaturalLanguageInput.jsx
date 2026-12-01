import React, { useMemo, useState } from 'react';

const MAX_LENGTH = 10000;

export function NaturalLanguageInput({ loading, response, error, onSubmit, onTextChange }) {
  const [text, setText] = useState('');
  const valid = useMemo(() => text.trim().length > 0 && text.length <= MAX_LENGTH, [text]);

  const handleChange = (event) => {
    const next = event.target.value;
    setText(next);
    onTextChange?.(next);
  };

  const submit = (event) => {
    event.preventDefault();
    if (valid && !loading) onSubmit(text);
  };

  const statusMessage = response?.message || error?.message;
  const retryHint = error?.retryAfter
    ? ` Puedes volver a intentarlo en ${error.retryAfter} segundos.`
    : '';

  return (
    <section className="natural-language-card" aria-labelledby="natural-language-title">
      <div className="natural-language-header">
        <div>
          <h3 id="natural-language-title">Formulación automática con IA</h3>
          <p className="natural-language-description">
            Describe el problema en lenguaje natural y obtén una propuesta editable para el formulario.
          </p>
        </div>
        <span className="ai-badge">IA</span>
      </div>
      <p className="privacy-notice">
        El enunciado se procesa con un proveedor externo de IA. No ingreses datos personales, confidenciales o sensibles.
      </p>
      <form onSubmit={submit}>
        <label className="form-label" htmlFor="natural-language-text">Enunciado del problema</label>
        <textarea
          id="natural-language-text"
          className="natural-language-textarea"
          value={text}
          onChange={handleChange}
          maxLength={MAX_LENGTH}
          rows={5}
          placeholder="Ej.: Una empresa maximiza la ganancia produciendo mochilas y carteras..."
          aria-describedby="natural-language-help natural-language-warning"
        />
        <div className="natural-language-meta">
          <span id="natural-language-help">{text.length.toLocaleString('es-CO')} / 10.000</span>
          <span className="natural-language-warning" id="natural-language-warning">
            Una formulación exitosa reemplazará los datos actuales. Revisa el modelo antes de resolverlo.
          </span>
        </div>
        <button type="submit" className="btn btn-primary" disabled={!valid || loading}>
          {loading ? 'Formulando problema…' : 'Formular problema'}
        </button>
      </form>

      {(response || error) && (
        <div className={`formulation-feedback ${response?.status === 'success' ? 'feedback-success' : 'feedback-error'}`} role="status">
          <p><strong>{response?.status === 'success' ? 'Propuesta cargada.' : 'No se pudo cargar la propuesta.'}</strong></p>
          {statusMessage && <p>{statusMessage}{retryHint}</p>}
          {response?.status === 'success' && (
            <>
              <p>Revisa variables, signos y coeficientes antes de resolver.</p>
              <ul className="semantic-variable-list">
                {response.variables.map((name, index) => <li key={`${name}-${index}`}><code>x{index + 1}</code>: {name}</li>)}
              </ul>
              {response.warnings?.length > 0 && (
                <ul>{response.warnings.map((warning, index) => <li key={`${warning}-${index}`}>{warning}</li>)}</ul>
              )}
            </>
          )}
          {response && response.status !== 'success' && <p>El formulario actual y cualquier resultado previo se conservaron.</p>}
        </div>
      )}
    </section>
  );
}
