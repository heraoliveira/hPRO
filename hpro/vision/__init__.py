"""Leitura da tela."""
import cv2

# As imagens são pequenas: dividir cada conta entre todos os núcleos gastava mais CPU do que poupava tempo (RN-129).
cv2.setNumThreads(1)
