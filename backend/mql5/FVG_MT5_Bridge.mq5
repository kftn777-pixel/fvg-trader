//+------------------------------------------------------------------+
//| FVG Trader -> MT5 bridge EA (any broker, incl. Bybit MT5)         |
//| Polls the app for signals, opens orders with app SL/TP, risk-%    |
//| lot sizing, moves SL to breakeven, executes cancel/close/stop-all,|
//| reports account type, errors and profit of closed trades.         |
//| v3: sends the broker symbol list and H4/D/W candles to the app    |
//|     (candle source «MetaTrader 5» in Settings).                   |
//| v4: swap spec + average commission per lot from deal history      |
//|     (backtest costs), feed errors reported to the app.            |
//| v5: exact margin for the Margin Call guard — margin of every      |
//|     position / limit (pm=) and of a new order before it is sent   |
//|     (CHECK -> report «margin»), both via OrderCalcMargin.         |
//| v6: take-profit grid — GRID|oid|L1..L4|lots: 70% of the lot at L1 |
//|     (stop -> breakeven), 7.5% at L2, L3, L4, the rest at the TP;  |
//|     partial closes reported as «partial».                         |
//| v7: any grid — GRID2|oid|lots|be|trail|L1,C1;L2,C2… (Ck = share  |
//|     of the lot closed by level k), stop to breakeven and/or       |
//|     trailing stop after the first part; floating profit of every  |
//|     position (pp=) for the open-positions view.                   |
//| v8: manual partial close from the app — CMD|id|oid|partialNN      |
//|     closes NN% of the position's current lot.                     |
//| v9: «По графику» — CMD|id|oid|tp:PRICE moves the take of an open  |
//|     position or a pending order (last level of the chart grid).   |
//| v10: position card in Telegram — CMD|id|oid|sl:PRICE moves the    |
//|     stop of an open position (cancel point, −10 % of profit).     |
//| Сервис > Настройки > Советники > Разрешить WebRequest для:        |
//|   {{HOST}}                                                         |
//+------------------------------------------------------------------+
#property strict
#property version "10.00"
#include <Trade/Trade.mqh>

input string InpUrl      = "{{URL}}";
input string InpToken    = "{{TOKEN}}";
input int    InpPollSec  = 5;
input long   InpMagic    = 770077;
input int    InpSlippage = 20;
input bool   InpFeed     = true;   // send candles and symbol list to the app

CTrade trade;
double gRisk = 0.5, gDailyLoss = 3.0;
int    gMaxOpen = 5;
bool   gHalted = false;
string gConn = "ещё не было опроса", gLastErr = "нет", gLastPoll = "—", gFeed = "ещё не было запросов", gFeedErr = "";
string gCommSym[];
double gCommSum[], gCommVol[];
datetime gCommAt = 0;

struct ClosedDeal { ulong deal; long pos; double price, profit, vol; long reason; };

int OnInit()
{
   trade.SetExpertMagicNumber(InpMagic);
   trade.SetDeviationInPoints(InpSlippage);
   EventSetTimer(MathMax(2, InpPollSec));
   Print("FVG MT5 bridge v8 started: ", InpUrl);
   ShowStatus();
   return(INIT_SUCCEEDED);
}
void OnDeinit(const int reason) { EventKillTimer(); Comment(""); }

string UrlEncode(string s)
{
   uchar b[];
   int n = StringToCharArray(s, b, 0, WHOLE_ARRAY, CP_UTF8);
   string out = "";
   for(int i = 0; i < n; i++)
   {
      uchar c = b[i];
      if(c == 0) break;
      if((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '-' || c == '_' || c == '.' || c == '~') out += CharToString(c);
      else out += StringFormat("%%%02X", c);
   }
   return out;
}

string AccountKind()
{
   long m = AccountInfoInteger(ACCOUNT_TRADE_MODE);
   return m == ACCOUNT_TRADE_MODE_DEMO ? "demo" : (m == ACCOUNT_TRADE_MODE_REAL ? "real" : "contest");
}

bool AlgoAllowed()
{
   return TerminalInfoInteger(TERMINAL_TRADE_ALLOWED) && MQLInfoInteger(MQL_TRADE_ALLOWED) && AccountInfoInteger(ACCOUNT_TRADE_EXPERT);
}

void ShowStatus()
{
   string kind = AccountKind() == "demo" ? "ДЕМО" : (AccountKind() == "real" ? "РЕАЛЬНЫЙ" : "конкурс");
   Comment("FVG MT5 Bridge v8 · ", AccountInfoString(ACCOUNT_COMPANY), " · счёт ", AccountInfoInteger(ACCOUNT_LOGIN), " (", kind, ")\n",
           "Связь с приложением: ", gConn, " · последний опрос ", gLastPoll, "\n",
           "Алготорговля: ", (AlgoAllowed() ? "включена" : "ВЫКЛЮЧЕНА — нажмите «Алготорговля» на панели"), "\n",
           "Стоп всё: ", (gHalted ? "ДА" : "нет"), " · риск ", DoubleToString(gRisk, 2), "% · макс. сделок ", gMaxOpen, "\n",
           "Свечи для приложения: ", (InpFeed ? gFeed : "выключено (InpFeed=false)"), "\n",
           "Последняя ошибка: ", gLastErr);
}

string Http(string method, string url, string body)
{
   char data[], result[];
   string headers = "Content-Type: application/x-www-form-urlencoded\r\n", rh;
   if(body != "") StringToCharArray(body, data, 0, StringLen(body));
   ResetLastError();
   int code = WebRequest(method, url, headers, 5000, data, result, rh);
   if(code == 200) return CharArrayToString(result, 0, WHOLE_ARRAY, CP_UTF8);
   int err = GetLastError();
   if(code == -1 && err == 4014) gConn = "ОШИБКА — адрес не добавлен в «Разрешить WebRequest» (Сервис → Настройки → Советники)";
   else if(code == -1) gConn = "ОШИБКА — нет соединения с " + InpUrl + " (код " + IntegerToString(err) + ")";
   else if(code == 403) gConn = "ОШИБКА — неверный ключ, скачайте советник заново";
   else gConn = "ОШИБКА — приложение ответило " + IntegerToString(code) + " (проверьте адрес; preview засыпает)";
   Print("WebRequest ", url, " failed: ", code, " err ", err);
   return "";
}

bool Report(string oid, string status, string ticket, double price, double lots, string note, string extra = "")
{
   string b = "token=" + UrlEncode(InpToken) + "&oid=" + UrlEncode(oid) + "&status=" + status + "&ticket=" + ticket +
              "&price=" + DoubleToString(price, 8) + "&lots=" + DoubleToString(lots, 2) + "&note=" + UrlEncode(note) + extra;
   if(status == "rejected") gLastErr = oid + ": " + note;
   return Http("POST", InpUrl + "/api/ea/report", b) != "";
}

double DayStartBalance()
{
   string key = "fvg_day_" + TimeToString(TimeCurrent(), TIME_DATE);
   if(!GlobalVariableCheck(key)) GlobalVariableSet(key, AccountInfoDouble(ACCOUNT_BALANCE));
   return GlobalVariableGet(key);
}

bool DailyLossHit()
{
   double start = DayStartBalance();
   return start > 0 && AccountInfoDouble(ACCOUNT_EQUITY) < start * (1.0 - gDailyLoss / 100.0);
}

string OpenPositions()
{
   string s = "";
   for(int i = PositionsTotal() - 1; i >= 0; i--)
      if(PositionGetTicket(i) > 0 && PositionGetInteger(POSITION_MAGIC) == InpMagic) s += UrlEncode(PositionGetString(POSITION_COMMENT)) + ",";
   return s;
}

string PendingOrders()
{
   string s = "";
   for(int i = OrdersTotal() - 1; i >= 0; i--)
      if(OrderGetTicket(i) > 0 && OrderGetInteger(ORDER_MAGIC) == InpMagic) s += UrlEncode(OrderGetString(ORDER_COMMENT)) + ",";
   return s;
}

int OurCount()
{
   int n = 0;
   for(int i = PositionsTotal() - 1; i >= 0; i--) if(PositionGetTicket(i) > 0 && PositionGetInteger(POSITION_MAGIC) == InpMagic) n++;
   for(int i = OrdersTotal() - 1; i >= 0; i--) if(OrderGetTicket(i) > 0 && OrderGetInteger(ORDER_MAGIC) == InpMagic) n++;
   return n;
}

double Lots(string sym, double entry, double sl)
{
   double tv = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_VALUE), ts = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_SIZE);
   double step = SymbolInfoDouble(sym, SYMBOL_VOLUME_STEP), mn = SymbolInfoDouble(sym, SYMBOL_VOLUME_MIN), mx = SymbolInfoDouble(sym, SYMBOL_VOLUME_MAX);
   double dist = MathAbs(entry - sl);
   if(tv <= 0 || ts <= 0 || dist <= 0 || step <= 0) return 0;
   double risk = AccountInfoDouble(ACCOUNT_BALANCE) * gRisk / 100.0;
   double lots = MathFloor(risk / (dist / ts * tv) / step) * step;
   if(lots < mn) return 0;
   return MathMin(lots, mx);
}

// Exact margin of our positions and pending orders: "oid:margin," (Margin Call guard, v5).
string PosMargins()
{
   string s = "";
   double m = 0;
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      if(PositionGetTicket(i) == 0 || PositionGetInteger(POSITION_MAGIC) != InpMagic) continue;
      ENUM_ORDER_TYPE t = PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY ? ORDER_TYPE_BUY : ORDER_TYPE_SELL;
      if(OrderCalcMargin(t, PositionGetString(POSITION_SYMBOL), PositionGetDouble(POSITION_VOLUME), PositionGetDouble(POSITION_PRICE_OPEN), m))
         s += UrlEncode(PositionGetString(POSITION_COMMENT)) + ":" + DoubleToString(m, 2) + ",";
   }
   for(int i = OrdersTotal() - 1; i >= 0; i--)
   {
      if(OrderGetTicket(i) == 0 || OrderGetInteger(ORDER_MAGIC) != InpMagic) continue;
      long ot = OrderGetInteger(ORDER_TYPE);
      ENUM_ORDER_TYPE t = (ot == ORDER_TYPE_BUY_LIMIT || ot == ORDER_TYPE_BUY_STOP || ot == ORDER_TYPE_BUY_STOP_LIMIT) ? ORDER_TYPE_BUY : ORDER_TYPE_SELL;
      if(OrderCalcMargin(t, OrderGetString(ORDER_SYMBOL), OrderGetDouble(ORDER_VOLUME_CURRENT), OrderGetDouble(ORDER_PRICE_OPEN), m))
         s += UrlEncode(OrderGetString(ORDER_COMMENT)) + ":" + DoubleToString(m, 2) + ",";
   }
   return s;
}

// CHECK|oid|symbol|dir|type|entry|sl -> lot as in DoOrder and its exact margin (−1 when the broker cannot calculate it).
void DoCheck(string &f[])
{
   string oid = f[1], sym = f[2], dir = f[3], typ = f[4];
   double entry = StringToDouble(f[5]), sl = StringToDouble(f[6]), m = -1;
   if(!SymbolSelect(sym, true)) { Report(oid, "margin", "", 0, 0, "-1"); return; }
   int dg = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);
   sl = NormalizeDouble(sl, dg); entry = NormalizeDouble(entry, dg);
   double px = dir == "long" ? SymbolInfoDouble(sym, SYMBOL_ASK) : SymbolInfoDouble(sym, SYMBOL_BID);
   double prc = typ == "market" ? px : entry;
   double lots = Lots(sym, prc, sl);
   if(lots <= 0) m = 0;
   else if(!OrderCalcMargin(dir == "long" ? ORDER_TYPE_BUY : ORDER_TYPE_SELL, sym, lots, prc, m)) m = -1;
   Report(oid, "margin", "", prc, lots, DoubleToString(m, 2));
}

void DoOrder(string &f[])
{
   string oid = f[1], sym = f[2], dir = f[3], typ = f[4];
   double entry = StringToDouble(f[5]), sl = StringToDouble(f[6]), tp = StringToDouble(f[7]);
   if(!AlgoAllowed()) { Report(oid, "rejected", "", 0, 0, "algo_off"); return; }
   if(gHalted || DailyLossHit()) { Report(oid, "rejected", "", 0, 0, "halted_or_daily_loss"); return; }
   if(OurCount() >= gMaxOpen) { Report(oid, "rejected", "", 0, 0, "max_open"); return; }
   if(!SymbolSelect(sym, true)) { Report(oid, "rejected", "", 0, 0, "unknown_symbol_" + sym); return; }
   int dg = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);
   sl = NormalizeDouble(sl, dg); tp = NormalizeDouble(tp, dg); entry = NormalizeDouble(entry, dg);
   double px = dir == "long" ? SymbolInfoDouble(sym, SYMBOL_ASK) : SymbolInfoDouble(sym, SYMBOL_BID);
   double lots = Lots(sym, typ == "market" ? px : entry, sl);
   if(lots <= 0) { Report(oid, "rejected", "", 0, 0, "lot_too_small"); return; }
   bool ok;
   if(typ == "market") ok = dir == "long" ? trade.Buy(lots, sym, 0, sl, tp, oid) : trade.Sell(lots, sym, 0, sl, tp, oid);
   else ok = dir == "long" ? trade.BuyLimit(lots, entry, sym, sl, tp, ORDER_TIME_GTC, 0, oid) : trade.SellLimit(lots, entry, sym, sl, tp, ORDER_TIME_GTC, 0, oid);
   uint rc = trade.ResultRetcode();
   if(ok && (rc == TRADE_RETCODE_DONE || rc == TRADE_RETCODE_PLACED))
      Report(oid, typ == "market" ? "filled" : "placed", IntegerToString((long)(trade.ResultOrder())), trade.ResultPrice(), lots, typ == "market" ? "filled" : "placed");
   else Report(oid, "rejected", "", 0, 0, "retcode_" + IntegerToString((int)rc) + " " + trade.ResultRetcodeDescription() + " " + trade.ResultComment());
}

void Manage(string oid, double be)
{
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong t = PositionGetTicket(i);
      if(t == 0 || PositionGetInteger(POSITION_MAGIC) != InpMagic || PositionGetString(POSITION_COMMENT) != oid) continue;
      string sym = PositionGetString(POSITION_SYMBOL);
      double open = PositionGetDouble(POSITION_PRICE_OPEN), sl = PositionGetDouble(POSITION_SL), tp = PositionGetDouble(POSITION_TP);
      bool lng = PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY;
      double px = lng ? SymbolInfoDouble(sym, SYMBOL_BID) : SymbolInfoDouble(sym, SYMBOL_ASK);
      bool reached = lng ? px >= be : px <= be;
      bool notYet = lng ? sl < open : (sl > open || sl == 0);
      if(reached && notYet && trade.PositionModify(t, open, tp)) Report(oid, "filled", IntegerToString((long)t), open, 0, "sl_to_breakeven");
   }
}

// Take-profit grid (v6): cumulative share of the original lot to be closed at each level.
void Grid(string &f[])
{
   string oid = f[1];
   double cum[4] = {0.70, 0.775, 0.85, 0.925};
   double lv[4];
   for(int k = 0; k < 4; k++) lv[k] = StringToDouble(f[2 + k]);
   double vol0 = StringToDouble(f[6]);
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong t = PositionGetTicket(i);
      if(t == 0 || PositionGetInteger(POSITION_MAGIC) != InpMagic || PositionGetString(POSITION_COMMENT) != oid) continue;
      string sym = PositionGetString(POSITION_SYMBOL);
      bool lng = PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY;
      double vol = PositionGetDouble(POSITION_VOLUME), open = PositionGetDouble(POSITION_PRICE_OPEN);
      double sl = PositionGetDouble(POSITION_SL), tp = PositionGetDouble(POSITION_TP);
      double px = lng ? SymbolInfoDouble(sym, SYMBOL_BID) : SymbolInfoDouble(sym, SYMBOL_ASK);
      double step = SymbolInfoDouble(sym, SYMBOL_VOLUME_STEP), vmin = SymbolInfoDouble(sym, SYMBOL_VOLUME_MIN);
      if(vol0 <= 0 || step <= 0) return;
      for(int k = 3; k >= 0; k--)
      {
         bool reached = lng ? px >= lv[k] : px <= lv[k];
         if(!reached) continue;
         double q = MathFloor((vol0 * cum[k] - (vol0 - vol)) / step + 1e-9) * step;
         if(q >= vmin && vol - q >= vmin - 1e-9) trade.PositionClosePartial(t, NormalizeDouble(q, 8));
         break;
      }
      bool first = lng ? px >= lv[0] : px <= lv[0];
      bool notYet = lng ? sl < open : (sl > open || sl == 0);
      if((first || vol < vol0 - step / 2) && notYet && PositionSelectByTicket(t) && trade.PositionModify(t, open, tp))
         Report(oid, "filled", IntegerToString((long)t), open, 0, "grid_breakeven");
   }
}

// Floating profit (profit + swap) of our positions: "oid:money," (v7).
string PosProfits()
{
   string s = "";
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      if(PositionGetTicket(i) == 0 || PositionGetInteger(POSITION_MAGIC) != InpMagic) continue;
      s += UrlEncode(PositionGetString(POSITION_COMMENT)) + ":" + DoubleToString(PositionGetDouble(POSITION_PROFIT) + PositionGetDouble(POSITION_SWAP), 2) + ",";
   }
   return s;
}

// Any grid (v7): GRID2|oid|lots|be|trail|L1,C1;L2,C2… — Ck = cumulative share of the original lot closed at level k.
// After the first part: stop to breakeven (be=1) and/or trailing stop at `trail` price distance behind the current price.
void Grid2(string &f[])
{
   string oid = f[1];
   double vol0 = StringToDouble(f[2]), trail = StringToDouble(f[4]);
   bool be = f[3] == "1";
   string parts[];
   int n = f[5] == "-" ? 0 : StringSplit(f[5], ';', parts);
   double lv[], cm[];
   ArrayResize(lv, n);
   ArrayResize(cm, n);
   for(int k = 0; k < n; k++)
   {
      string p[];
      if(StringSplit(parts[k], ',', p) < 2) return;
      lv[k] = StringToDouble(p[0]);
      cm[k] = StringToDouble(p[1]);
   }
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong t = PositionGetTicket(i);
      if(t == 0 || PositionGetInteger(POSITION_MAGIC) != InpMagic || PositionGetString(POSITION_COMMENT) != oid) continue;
      string sym = PositionGetString(POSITION_SYMBOL);
      bool lng = PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY;
      double vol = PositionGetDouble(POSITION_VOLUME), open = PositionGetDouble(POSITION_PRICE_OPEN);
      double sl = PositionGetDouble(POSITION_SL), tp = PositionGetDouble(POSITION_TP);
      double px = lng ? SymbolInfoDouble(sym, SYMBOL_BID) : SymbolInfoDouble(sym, SYMBOL_ASK);
      double step = SymbolInfoDouble(sym, SYMBOL_VOLUME_STEP), vmin = SymbolInfoDouble(sym, SYMBOL_VOLUME_MIN);
      double pt = SymbolInfoDouble(sym, SYMBOL_POINT);
      int dg = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);
      if(vol0 <= 0 || step <= 0 || n == 0) return;
      for(int k = n - 1; k >= 0; k--)
      {
         bool reached = lng ? px >= lv[k] : px <= lv[k];
         if(!reached) continue;
         double q = MathFloor((vol0 * cm[k] - (vol0 - vol)) / step + 1e-9) * step;
         if(q >= vmin && vol - q >= vmin - 1e-9) trade.PositionClosePartial(t, NormalizeDouble(q, 8));
         break;
      }
      bool first = lng ? px >= lv[0] : px <= lv[0];
      if(!(first || vol < vol0 - step / 2) || !PositionSelectByTicket(t)) continue;
      double nsl = sl;
      if(be) nsl = lng ? MathMax(nsl, open) : (nsl == 0 ? open : MathMin(nsl, open));
      if(trail > 0)
      {
         double c = lng ? px - trail : px + trail;
         nsl = lng ? MathMax(nsl, c) : (nsl == 0 ? c : MathMin(nsl, c));
      }
      nsl = NormalizeDouble(nsl, dg);
      double minStep = MathMax(pt * 5, trail * 0.05);
      bool better = lng ? nsl > sl + minStep / 2 : (sl == 0 || nsl < sl - minStep / 2);
      if(!better || (lng ? nsl >= px : nsl <= px)) continue;
      bool wasLoss = lng ? sl < open : (sl > open || sl == 0);
      if(trade.PositionModify(t, nsl, tp) && wasLoss)
         Report(oid, "filled", IntegerToString((long)t), open, 0, trail > 0 ? "grid_trailing" : "grid_breakeven");
   }
}

string PartialOid(string oid, double share)
{
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong t = PositionGetTicket(i);
      if(t == 0 || PositionGetInteger(POSITION_MAGIC) != InpMagic || PositionGetString(POSITION_COMMENT) != oid) continue;
      string sym = PositionGetString(POSITION_SYMBOL);
      double vol = PositionGetDouble(POSITION_VOLUME);
      double step = SymbolInfoDouble(sym, SYMBOL_VOLUME_STEP), vmin = SymbolInfoDouble(sym, SYMBOL_VOLUME_MIN);
      if(step <= 0) return "partial fail: шаг лота 0";
      double q = MathFloor(vol * share / step + 1e-9) * step;
      if(q < vmin || vol - q < vmin - 1e-9) return "partial fail: лот " + DoubleToString(vol, 2) + " нельзя разделить (мин. " + DoubleToString(vmin, 2) + ")";
      if(!trade.PositionClosePartial(t, NormalizeDouble(q, 8))) return "partial fail: " + IntegerToString((int)trade.ResultRetcode());
      return "partial ok " + DoubleToString(q, 2) + " из " + DoubleToString(vol, 2);
   }
   return "partial fail: позиция не найдена";
}

string SetTpOid(string oid, double tp)
{
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong t = PositionGetTicket(i);
      if(t == 0 || PositionGetInteger(POSITION_MAGIC) != InpMagic || PositionGetString(POSITION_COMMENT) != oid) continue;
      int dg = (int)SymbolInfoInteger(PositionGetString(POSITION_SYMBOL), SYMBOL_DIGITS);
      if(trade.PositionModify(t, PositionGetDouble(POSITION_SL), NormalizeDouble(tp, dg))) return "tp ok " + DoubleToString(tp, dg);
      return "tp fail: " + IntegerToString((int)trade.ResultRetcode());
   }
   for(int i = OrdersTotal() - 1; i >= 0; i--)
   {
      ulong t = OrderGetTicket(i);
      if(t == 0 || OrderGetInteger(ORDER_MAGIC) != InpMagic || OrderGetString(ORDER_COMMENT) != oid) continue;
      int dg = (int)SymbolInfoInteger(OrderGetString(ORDER_SYMBOL), SYMBOL_DIGITS);
      if(trade.OrderModify(t, OrderGetDouble(ORDER_PRICE_OPEN), OrderGetDouble(ORDER_SL), NormalizeDouble(tp, dg),
                           (ENUM_ORDER_TYPE_TIME)OrderGetInteger(ORDER_TYPE_TIME), (datetime)OrderGetInteger(ORDER_TIME_EXPIRATION)))
         return "tp ok " + DoubleToString(tp, dg);
      return "tp fail: " + IntegerToString((int)trade.ResultRetcode());
   }
   return "tp fail: позиция не найдена";
}

string SetSlOid(string oid, double sl)
{
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong t = PositionGetTicket(i);
      if(t == 0 || PositionGetInteger(POSITION_MAGIC) != InpMagic || PositionGetString(POSITION_COMMENT) != oid) continue;
      int dg = (int)SymbolInfoInteger(PositionGetString(POSITION_SYMBOL), SYMBOL_DIGITS);
      if(trade.PositionModify(t, NormalizeDouble(sl, dg), PositionGetDouble(POSITION_TP))) return "sl ok " + DoubleToString(sl, dg);
      return "sl fail: " + IntegerToString((int)trade.ResultRetcode());
   }
   return "sl fail: позиция не найдена";
}

void CloseOid(string oid, bool all)
{
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong t = PositionGetTicket(i);
      if(t > 0 && PositionGetInteger(POSITION_MAGIC) == InpMagic && (all || PositionGetString(POSITION_COMMENT) == oid)) trade.PositionClose(t);
   }
   for(int i = OrdersTotal() - 1; i >= 0; i--)
   {
      ulong t = OrderGetTicket(i);
      if(t > 0 && OrderGetInteger(ORDER_MAGIC) == InpMagic && (all || OrderGetString(ORDER_COMMENT) == oid)) trade.OrderDelete(t);
   }
}

string ReasonCode(long r)
{
   if(r == DEAL_REASON_SL) return "sl";
   if(r == DEAL_REASON_TP) return "tp";
   if(r == DEAL_REASON_SO) return "so";
   if(r == DEAL_REASON_EXPERT) return "expert";
   return "manual";
}

// Closed deals of our positions (last 3 days) -> profit report, each deal once (GlobalVariable mark).
void ReportClosed()
{
   if(!HistorySelect(TimeCurrent() - 3 * 86400, TimeCurrent() + 3600)) return;
   ClosedDeal list[];
   int n = HistoryDealsTotal();
   for(int i = 0; i < n; i++)
   {
      ulong d = HistoryDealGetTicket(i);
      if(d == 0) continue;
      long e = HistoryDealGetInteger(d, DEAL_ENTRY);
      if(e != DEAL_ENTRY_OUT && e != DEAL_ENTRY_INOUT && e != DEAL_ENTRY_OUT_BY) continue;
      if(GlobalVariableCheck("fvg_d_" + IntegerToString((long)d))) continue;
      int k = ArraySize(list);
      ArrayResize(list, k + 1);
      list[k].deal = d;
      list[k].pos = HistoryDealGetInteger(d, DEAL_POSITION_ID);
      list[k].price = HistoryDealGetDouble(d, DEAL_PRICE);
      list[k].vol = HistoryDealGetDouble(d, DEAL_VOLUME);
      list[k].reason = HistoryDealGetInteger(d, DEAL_REASON);
      list[k].profit = HistoryDealGetDouble(d, DEAL_PROFIT) + HistoryDealGetDouble(d, DEAL_SWAP) + HistoryDealGetDouble(d, DEAL_COMMISSION);
   }
   for(int k = 0; k < ArraySize(list); k++)
   {
      string mark = "fvg_d_" + IntegerToString((long)list[k].deal);
      if(!HistorySelectByPosition(list[k].pos)) continue;
      string oid = "";
      double open = 0, comm = 0;
      bool ours = false;
      for(int j = 0; j < HistoryDealsTotal(); j++)
      {
         ulong d = HistoryDealGetTicket(j);
         if(d == 0 || HistoryDealGetInteger(d, DEAL_ENTRY) != DEAL_ENTRY_IN) continue;
         ours = HistoryDealGetInteger(d, DEAL_MAGIC) == InpMagic;
         oid = HistoryDealGetString(d, DEAL_COMMENT);
         open = HistoryDealGetDouble(d, DEAL_PRICE);
         comm = HistoryDealGetDouble(d, DEAL_COMMISSION);
         break;
      }
      if(!ours) { GlobalVariableSet(mark, 1); continue; }
      string extra = "&profit=" + DoubleToString(list[k].profit + comm, 2) + "&open=" + DoubleToString(open, 8) +
                     "&reason=" + ReasonCode(list[k].reason) + "&deal=" + IntegerToString((long)list[k].deal);
      bool still = PositionSelectByTicket((ulong)list[k].pos);
      if(still) extra = "&profit=" + DoubleToString(list[k].profit, 2) + "&open=" + DoubleToString(open, 8) + "&deal=" + IntegerToString((long)list[k].deal);
      if(Report(oid, still ? "partial" : "closed", IntegerToString(list[k].pos), list[k].price, list[k].vol, still ? "partial" : "closed", extra)) GlobalVariableSet(mark, 1);
   }
}


//--- candle feed (v3) ------------------------------------------------
int ServerOffset()
{
   long d = (long)(TimeTradeServer() - TimeGMT());
   return (int)(MathRound(d / 1800.0) * 1800);
}

ENUM_TIMEFRAMES Tf(string s)
{
   if(s == "H1") return PERIOD_H1;
   if(s == "D") return PERIOD_D1;
   if(s == "W") return PERIOD_W1;
   return PERIOD_H4;
}

string Clean(string s)
{
   StringReplace(s, "|", "/");
   StringReplace(s, "\n", " ");
   StringReplace(s, "\r", " ");
   return s;
}

string PostText(string path, string body)
{
   char data[], result[];
   string rh;
   int n = StringToCharArray(body, data, 0, WHOLE_ARRAY, CP_UTF8);
   if(n > 0) ArrayResize(data, n - 1);
   ResetLastError();
   int code = WebRequest("POST", InpUrl + path, "Content-Type: text/plain; charset=utf-8\r\n", 30000, data, result, rh);
   if(code == 200) return CharArrayToString(result, 0, WHOLE_ARRAY, CP_UTF8);
   gFeed = "ОШИБКА отправки свечей: код " + IntegerToString(code) + " err " + IntegerToString(GetLastError());
   gFeedErr = "post " + IntegerToString(code) + " err " + IntegerToString(GetLastError());
   Print("POST ", path, " failed: ", code);
   return "";
}

string D(double v, int dg) { return DoubleToString(v, dg); }

string Swap(string s)
{
   return IntegerToString(SymbolInfoInteger(s, SYMBOL_SWAP_MODE)) + "|" + D(SymbolInfoDouble(s, SYMBOL_SWAP_LONG), 4) + "|" +
          D(SymbolInfoDouble(s, SYMBOL_SWAP_SHORT), 4) + "|" + IntegerToString(SymbolInfoInteger(s, SYMBOL_SWAP_ROLLOVER3DAYS));
}

// Average commission per lot (round turn) by symbol from the last 90 days of account deals; refreshed hourly.
void LoadCommissions()
{
   if(gCommAt > 0 && TimeCurrent() - gCommAt < 3600) return;
   gCommAt = TimeCurrent();
   ArrayResize(gCommSym, 0);
   ArrayResize(gCommSum, 0);
   ArrayResize(gCommVol, 0);
   if(!HistorySelect(TimeCurrent() - 90 * 86400, TimeCurrent() + 3600)) return;
   int n = HistoryDealsTotal();
   for(int i = 0; i < n; i++)
   {
      ulong d = HistoryDealGetTicket(i);
      if(d == 0) continue;
      string s = HistoryDealGetString(d, DEAL_SYMBOL);
      if(s == "") continue;
      int k = -1;
      for(int j = 0; j < ArraySize(gCommSym); j++) if(gCommSym[j] == s) { k = j; break; }
      if(k < 0)
      {
         k = ArraySize(gCommSym);
         ArrayResize(gCommSym, k + 1);
         ArrayResize(gCommSum, k + 1);
         ArrayResize(gCommVol, k + 1);
         gCommSym[k] = s;
         gCommSum[k] = 0;
         gCommVol[k] = 0;
      }
      gCommSum[k] -= HistoryDealGetDouble(d, DEAL_COMMISSION);
      if(HistoryDealGetInteger(d, DEAL_ENTRY) == DEAL_ENTRY_IN) gCommVol[k] += HistoryDealGetDouble(d, DEAL_VOLUME);
   }
}

string Comm(string s)
{
   for(int j = 0; j < ArraySize(gCommSym); j++)
      if(gCommSym[j] == s && gCommVol[j] > 0) return D(gCommSum[j] / gCommVol[j], 4) + "|" + D(gCommVol[j], 2);
   return "-1|0";
}

string Spec(string s)
{
   return "P|" + s + "|" + D(SymbolInfoDouble(s, SYMBOL_TRADE_TICK_VALUE), 8) + "|" + D(SymbolInfoDouble(s, SYMBOL_TRADE_TICK_SIZE), 10) + "|" +
          D(SymbolInfoDouble(s, SYMBOL_VOLUME_MIN), 4) + "|" + D(SymbolInfoDouble(s, SYMBOL_VOLUME_STEP), 4) + "|" +
          D(SymbolInfoDouble(s, SYMBOL_VOLUME_MAX), 2) + "|" + IntegerToString(SymbolInfoInteger(s, SYMBOL_SPREAD)) + "|" +
          D(SymbolInfoDouble(s, SYMBOL_POINT), 10) + "|" + IntegerToString(SymbolInfoInteger(s, SYMBOL_DIGITS)) + "|" + Swap(s) + "|" + Comm(s) + "\n";
}

void SendSymbols()
{
   int total = SymbolsTotal(false);
   string body = "";
   bool first = true;
   for(int i = 0; i < total; i++)
   {
      string s = SymbolName(i, false);
      body += s + "|" + Clean(SymbolInfoString(s, SYMBOL_DESCRIPTION)) + "|" + Clean(SymbolInfoString(s, SYMBOL_PATH)) + "|" +
              IntegerToString(SymbolInfoInteger(s, SYMBOL_DIGITS)) + "|" + D(SymbolInfoDouble(s, SYMBOL_POINT), 10) + "|" +
              D(SymbolInfoDouble(s, SYMBOL_VOLUME_MIN), 4) + "|" + D(SymbolInfoDouble(s, SYMBOL_VOLUME_STEP), 4) + "|" +
              D(SymbolInfoDouble(s, SYMBOL_VOLUME_MAX), 2) + "|" + D(SymbolInfoDouble(s, SYMBOL_TRADE_CONTRACT_SIZE), 4) + "|" +
              D(SymbolInfoDouble(s, SYMBOL_TRADE_TICK_VALUE), 8) + "|" + D(SymbolInfoDouble(s, SYMBOL_TRADE_TICK_SIZE), 10) + "|" +
              IntegerToString(SymbolInfoInteger(s, SYMBOL_SPREAD)) + "|" + IntegerToString(SymbolInfoInteger(s, SYMBOL_TRADE_MODE)) + "|" +
              SymbolInfoString(s, SYMBOL_CURRENCY_PROFIT) + "|" + SymbolInfoString(s, SYMBOL_CURRENCY_BASE) + "|" + Swap(s) + "\n";
      if(StringLen(body) > 200000 || i == total - 1)
      {
         string q = "/api/ea/symbols?token=" + UrlEncode(InpToken) + "&reset=" + (first ? "1" : "0") + "&last=" + (i == total - 1 ? "1" : "0");
         if(PostText(q, body) == "") return;
         first = false;
         body = "";
      }
   }
   gFeed = "список символов отправлен (" + IntegerToString(total) + ")";
}

// Bars in broker server time; the app converts with &off=. The last (forming) bar is included for live charts.
string Series(string sym, string tf, long from, int count)
{
   if(!SymbolSelect(sym, true)) return "E|" + sym + "|" + tf + "|unknown_symbol\n";
   MqlRates r[];
   ArraySetAsSeries(r, false);
   ResetLastError();
   int n = from > 0 ? CopyRates(sym, Tf(tf), (datetime)from, TimeCurrent() + PeriodSeconds(Tf(tf)), r) : CopyRates(sym, Tf(tf), 0, count, r);
   if(n <= 0) return "E|" + sym + "|" + tf + "|copy_error_" + IntegerToString(GetLastError()) + "\n";
   int dg = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);
   string out = Spec(sym) + "S|" + sym + "|" + tf + "|" + IntegerToString(n) + "\n";
   for(int i = 0; i < n; i++)
      out += IntegerToString((long)r[i].time) + "," + D(r[i].open, dg) + "," + D(r[i].high, dg) + "," + D(r[i].low, dg) + "," + D(r[i].close, dg) + "\n";
   return out;
}

void Feed(string &need[], bool syms)
{
   if(!InpFeed) return;
   string q = "/api/ea/candles?token=" + UrlEncode(InpToken) + "&off=" + IntegerToString(ServerOffset());
   string body = "", errs = "";
   int sent = 0;
   LoadCommissions();
   for(int i = 0; i < ArraySize(need); i++)
   {
      string f[];
      if(StringSplit(need[i], '|', f) < 5) continue;
      string part = Series(f[1], f[2], StringToInteger(f[3]), (int)StringToInteger(f[4]));
      if(StringSubstr(part, 0, 2) == "E|") errs = StringSubstr(part, 2, StringLen(part) - 3);
      body += part;
      sent++;
      if(StringLen(body) > 600000) { if(PostText(q, body) == "") return; body = ""; }
   }
   if(body != "" && PostText(q, body) == "") return;
   if(sent > 0)
   {
      gFeed = "OK · рядов за последний опрос: " + IntegerToString(sent) + " · " + TimeToString(TimeLocal(), TIME_SECONDS) + (errs != "" ? " · ошибка: " + errs : "");
      gFeedErr = errs;
   }
   if(syms) SendSymbols();
}

void OnTimer()
{
   bool dd = DailyLossHit();
   string url = InpUrl + "/api/ea/poll?token=" + UrlEncode(InpToken) + "&account=" + IntegerToString(AccountInfoInteger(ACCOUNT_LOGIN)) +
                "&balance=" + DoubleToString(AccountInfoDouble(ACCOUNT_BALANCE), 2) + "&equity=" + DoubleToString(AccountInfoDouble(ACCOUNT_EQUITY), 2) +
                "&dd=" + (dd ? "1" : "0") + "&ver=10&off=" + IntegerToString(ServerOffset()) + "&ferr=" + UrlEncode(gFeedErr) + "&mode=" + AccountKind() + "&algo=" + (AlgoAllowed() ? "1" : "0") +
                "&cur=" + UrlEncode(AccountInfoString(ACCOUNT_CURRENCY)) + "&server=" + UrlEncode(AccountInfoString(ACCOUNT_SERVER)) +
                "&company=" + UrlEncode(AccountInfoString(ACCOUNT_COMPANY)) + "&lev=" + IntegerToString(AccountInfoInteger(ACCOUNT_LEVERAGE)) +
                "&mc=" + DoubleToString(AccountInfoDouble(ACCOUNT_MARGIN_SO_CALL), 1) + "&so=" + DoubleToString(AccountInfoDouble(ACCOUNT_MARGIN_SO_SO), 1) +
                "&somode=" + IntegerToString(AccountInfoInteger(ACCOUNT_MARGIN_SO_MODE)) + "&margin=" + DoubleToString(AccountInfoDouble(ACCOUNT_MARGIN), 2) +
                "&err=" + UrlEncode(gLastErr == "нет" ? "" : gLastErr) + "&open_pos=" + OpenPositions() + "&open_ord=" + PendingOrders() + "&pm=" + PosMargins() + "&pp=" + PosProfits();
   string resp = Http("GET", url, "");
   if(resp == "") { ShowStatus(); return; }
   gConn = "OK";
   gLastPoll = TimeToString(TimeLocal(), TIME_SECONDS);
   string lines[], need[];
   bool syms = false;
   int n = StringSplit(resp, '\n', lines);
   for(int i = 0; i < n; i++)
   {
      string f[];
      int k = StringSplit(lines[i], '|', f);
      if(k < 2) continue;
      if(f[0] == "CFG" && k >= 5) { gRisk = StringToDouble(f[1]); gMaxOpen = (int)StringToInteger(f[2]); gDailyLoss = StringToDouble(f[3]); gHalted = f[4] == "1"; }
      else if(f[0] == "ORDER" && k >= 8) DoOrder(f);
      else if(f[0] == "CHECK" && k >= 7) DoCheck(f);
      else if(f[0] == "GRID" && k >= 7) Grid(f);
      else if(f[0] == "GRID2" && k >= 6) Grid2(f);
      else if(f[0] == "MANAGE" && k >= 3) Manage(f[1], StringToDouble(f[2]));
      else if(f[0] == "CMD" && k >= 4)
      {
         string res = f[3];
         if(StringFind(f[3], "partial") == 0) res = PartialOid(f[2], StringToDouble(StringSubstr(f[3], 7)) / 100.0);
         else if(StringFind(f[3], "tp:") == 0) res = SetTpOid(f[2], StringToDouble(StringSubstr(f[3], 3)));
         else if(StringFind(f[3], "sl:") == 0) res = SetSlOid(f[2], StringToDouble(StringSubstr(f[3], 3)));
         else CloseOid(f[2], f[3] == "closeall");
         Report(f[1], "cmd_done", "", 0, 0, res);
      }
      else if(f[0] == "NEED" && k >= 5) { int m = ArraySize(need); ArrayResize(need, m + 1); need[m] = lines[i]; }
      else if(f[0] == "SYMS") syms = true;
   }
   ReportClosed();
   Feed(need, syms);
   ShowStatus();
}
