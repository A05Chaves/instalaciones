from openpyxl.chart.label import DataLabelList


def etiquetas_valor(formato, posicion):
    return DataLabelList(
        showVal=True, showLegendKey=False, showCatName=False,
        showSerName=False, showPercent=False, showBubbleSize=False,
        showLeaderLines=False, numFmt=formato, dLblPos=posicion,
    )
