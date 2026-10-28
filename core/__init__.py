"""Nucleo dell'applicazione: unità di misura, formati pagina, geometria.

Il pacchetto ``core`` non importa PySide6 per le parti "pure" (unità, formati,
geometria, modelli dati) in modo da poter essere testato senza interfaccia
grafica; i moduli che dipendono da Qt lo dichiarano esplicitamente.
"""
