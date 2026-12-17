#!/usr/bin/env python3
"""Plot rounded measured Cortex-A9 gross CPU time per inference (64,000 calls/model)."""
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
plt.rcParams.update({'font.family':'DejaVu Sans','svg.fonttype':'none','font.size':12})
names=['Original model','Retrained linear','Decision tree','GBT'];values=[.55,3.12,2.22,16.48]
fig,ax=plt.subplots(figsize=(11,3.5),facecolor='#0b1424');ax.set_facecolor('#0b1424')
ax.barh(names,values,color=['#a5b7d1','#55d9ed','#79dfb3','#ffb765'],height=.53);ax.invert_yaxis();ax.set_xlim(0,19)
for i,v in enumerate(values):ax.text(v+.2,i,f'{v:.2f} µs',va='center',color='#ecf3ff',weight='bold')
ax.set_xlabel('Gross CPU time per call (µs)',color='#a5b7d1',labelpad=10);ax.tick_params(colors='#a5b7d1',length=0,pad=8)
for sp in ax.spines.values():sp.set_visible(False)
ax.set_axisbelow(True);ax.xaxis.grid(True,color='#26364c',linewidth=.6);ax.set_title('Measured inference cost on Cortex-A9',loc='left',color='#ecf3ff',fontsize=14,pad=22,weight='bold')
fig.text(.02,.015,'Recorded board benchmark · rounded values · includes loop overhead · lower inference cost does not imply better scheduling',color='#a5b7d1',fontsize=9)
fig.tight_layout(rect=(0,.05,1,1));out=Path(__file__).resolve().parents[1]/'assets/inference-cost.svg';fig.savefig(out,facecolor=fig.get_facecolor());plt.close(fig);print(out)
