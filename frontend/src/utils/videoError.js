// Traduce l'eccezione di una chiamata di streaming in un messaggio
// utente *specifico* (invece del generico "Verifica la connessione").
// Usato da WatchPage sul catch di getEpisodeVideo.
export function describeVideoError(err) {
  const status = err?.response?.status
  const code = err?.code

  if (code === 'ECONNABORTED' || code === 'ETIMEDOUT' || /timeout/i.test(err?.message || '')) {
    return "Il server impiega troppo tempo a rispondere (probabilmente si è riavviato). Riprova tra qualche minuto."
  }
  if (status === 404) {
    return "Episodio non è disponibile online (404): il flusso potrebbe non essere ancora presente o essere stato rimosso."
  }
  if (status === 429) {
    return "Troppi tentativi (429): attendi un minuto e riprova."
  }
  if (status && status >= 500) {
    return `Il server di streaming ha restituito un errore (${status}). Riprova tra poco.`
  }
  if (err?.message && /Network Error/i.test(err.message)) {
    return "Errore di rete: controlla la connessione e riprova."
  }
  return "Errore durante il recupero del flusso video. Riprova tra poco."
}

export default describeVideoError
