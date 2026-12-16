"""KARail计划运行图导出；时间—站序，不表示实测速度或信号占用。"""
import base64
import io
import math
import os
from threading import RLock
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.font_manager as fm
from matplotlib.lines import Line2D
from visualization.timetable_view import build_timetable_view, time_seconds

_PLOT_LOCK = RLock()
for candidate in ('C:/Windows/Fonts/msyh.ttc', 'C:/Windows/Fonts/simhei.ttf',
                  '/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc',
                  '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc'):
    if os.path.isfile(candidate):
        fm.fontManager.addfont(candidate)
        plt.rcParams['font.family'] = fm.FontProperties(fname=candidate).get_name()
        break
plt.rcParams['axes.unicode_minus'] = False


def time_to_minutes(time_str):
    """保留秒，允许零点及显式跨日小时。"""
    return time_seconds(time_str) / 60


def _schedule(trains):
    result = {}
    for train in trains:
        train_id = train['train_id']
        if train_id in result:
            raise ValueError('运行图存在重复车次')
        result[train_id] = train.get('schedule', {}).get('stops', [])
    return result


def _draw(ax, view, side, title):
    start, end = [value/60 for value in view['time_range_seconds']]
    span = end-start
    step = 60 if span > 360 else 30 if span > 180 else 10
    ticks = list(range(math.ceil(start/step)*step, math.floor(end/step)*step+1, step))
    ax.set_xlim(start, end)
    ax.set_xticks(ticks)
    ax.set_xticklabels([f'{t//60:02d}:{t%60:02d}' for t in ticks], fontsize=9)
    ax.set_xlabel('时刻 · 24:xx为次日', fontsize=10)
    stations = view['stations']
    proportional = view.get('running_time_axis_available') is True
    positions = [s['running_time_position'] if proportional else s['position'] for s in stations]
    ax.set_yticks(positions)
    ax.set_yticklabels([f"{s['name']}  {s['code']}" for s in stations], fontsize=9)
    ax.set_ylim(positions[-1]+1, -1)
    ax.set_ylabel('站名线 · 项目运行时分比例' if proportional else '站名线 · 等距站序', fontsize=10)
    ax.set_facecolor('#fcfffc')
    minor_step = 2 if span<=180 else 10 if span<=480 else 60
    ax.set_xticks(list(range(math.ceil(start/minor_step)*minor_step, math.floor(end/minor_step)*minor_step+1,minor_step)),minor=True)
    ax.grid(axis='y', color='#7b9280', linewidth=.65)
    ax.grid(axis='x', which='major', color='#a0b4a2', linewidth=.75)
    ax.grid(axis='x', which='minor', color='#d4ded5', linewidth=.4)
    for hour in range(math.ceil(start/60)*60,math.floor(end/60)*60+1,60):ax.axvline(hour,color='#647d69',linewidth=1,zorder=1)
    ax.set_axisbelow(True)
    for spine in ax.spines.values(): spine.set_color('#c5d4e2')
    count = 0
    for index, train in enumerate(view['trains']):
        stops = train[side]
        if not stops: continue
        count += 1
        x=[]; y=[]
        for stop in stops:
            x.extend((stop['arrival_seconds']/60, stop['departure_seconds']/60))
            position=positions[stop['position']]
            y.extend((position, position))
        emphasized = train['changed']
        color = ('#bd342c' if side=='adjusted' else '#173b61') if emphasized else '#78857b'
        ax.plot(x,y,color=color,linewidth=1.6 if emphasized else .7,
                alpha=.95 if emphasized else .55,zorder=4 if emphasized else 2)
        if emphasized or len(view['trains']) <= 12:
            ax.annotate(train['train_id'], (x[-1], y[-1]), xytext=(3,6+14*(index%2)),
                        textcoords='offset points', color=color, fontsize=8,
                        bbox={'facecolor':'white','edgecolor':'none','alpha':.85,'pad':1},clip_on=True)
    ax.set_title(f'{title} · {count}列', loc='left', color='#153957',fontsize=13,fontweight='bold')


def _encode(fig):
    buffer=io.BytesIO()
    fig.savefig(buffer,format='png',dpi=120,facecolor='white')
    return base64.b64encode(buffer.getvalue()).decode('ascii')


def create_comparison_diagram(original_trains, optimized_trains, title='KARail 调度前后运行图'):
    """共享时间和站序轴；调整图只画实际返回节点。"""
    view=build_timetable_view(_schedule(original_trains),_schedule(optimized_trains))
    with _PLOT_LOCK:
        fig, axes=plt.subplots(2,1,figsize=(20,12),sharex=True,sharey=True)
        try:
            _draw(axes[0],view,'original','基本运行图 · 计划时刻')
            _draw(axes[1],view,'adjusted','调整运行图 · 求解器返回计划')
            axes[0].tick_params(labelbottom=True)
            fig.suptitle('KARail · 调度前后运行图',fontsize=17,color='#153957',fontweight='bold')
            fig.legend(handles=[Line2D([0],[0],color='#173b61',label='重点比较基本线'),
                                Line2D([0],[0],color='#bd342c',label='时刻变化调整线'),
                                Line2D([0],[0],color='#78857b',label='其余已返回列车')],
                       loc='lower center',ncol=3,frameon=False)
            axis_note = ('纵轴按项目最小运行时分比例（非里程、非运营方认证标尺）'
                         if view.get('running_time_axis_available') else '纵轴按等距站序（非里程比例）')
            fig.text(.5,.043,axis_note+'；未返回调整时刻不补画。',
                     ha='center',fontsize=9,color='#546b84')
            fig.tight_layout(rect=(0,.065,1,.965))
            return _encode(fig)
        finally: plt.close(fig)


def create_train_diagram(trains, output_path=None, return_base64=False):
    schedule=_schedule(trains)
    view=build_timetable_view(schedule,schedule)
    with _PLOT_LOCK:
        fig, ax=plt.subplots(figsize=(20,7))
        try:
            _draw(ax,view,'original','KARail · 计划运行图')
            fig.tight_layout()
            if return_base64: return _encode(fig)
            if output_path: fig.savefig(output_path,dpi=150,facecolor='white')
        finally: plt.close(fig)
