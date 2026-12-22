import { describe, it, expect } from 'vitest'
import { describeVideoError } from '../utils/videoError.js'

// L'helper traduce l'eccezione di axios in un messaggio utente specifico:
// serve a smettere di mostrare "Verifica la connessione" per un 404/429/5xx.
const axErr = (status, code) => ({
  response: status ? { status } : undefined,
  code,
  message: code ? `timeout of 90000ms exceeded` : 'Network Error',
})

describe('describeVideoError', () => {
  it('timeout -> "server in riavvio, riprova tra qualche minuto"', () => {
    const msg = describeVideoError(axErr(null, 'ECONNABORTED'))
    expect(msg.toLowerCase()).toContain('troppo tempo')
  })

  it('404 -> episodio non disponibile (messaggio specifico, non "connessione")', () => {
    const msg = describeVideoError(axErr(404))
    expect(msg).toContain('404')
    expect(msg.toLowerCase()).toContain('non è disponibile')
  })

  it('429 -> rate limit, suggerisce di attendere', () => {
    const msg = describeVideoError(axErr(429))
    expect(msg).toContain('429')
    expect(msg.toLowerCase()).toContain('minuto')
  })

  it('5xx -> errore server con codice', () => {
    const msg = describeVideoError(axErr(502))
    expect(msg).toContain('502')
  })

  it('errore generico (rete) -> messaggio neutro', () => {
    const msg = describeVideoError(new Error('Network Error'))
    expect(msg.length).toBeGreaterThan(0)
  })
})
