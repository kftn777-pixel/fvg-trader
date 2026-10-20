//+------------------------------------------------------------------+
//| FVG Trader -> Bybit MT5 bridge EA                                 |
//| Polls the app for signals, opens orders with app SL/TP, risk-%    |
//| lot sizing, moves SL to breakeven, executes cancel/close/stop-all,|
//| reports account type, errors and profit of closed trades.         |
//| Сервис > Настройки > Советники > Разрешить WebRequest для:        |
//|   {{HOST}}                                                         |
//+------------------------------------------------------------------+
#property strict
#property version "2.00"
#include <Trade/Trade.mqh>

input string InpUrl      = "{{URL}}";
input string InpToken    = "{{TOKEN}}";
input int    InpPollSec  = 5;
input long   InpMagic    = 770077;
input int    InpSlippage = 20;

CTrade trade;
double gRisk = 0.5, gDailyLoss = 3.0;
int    gMaxOpen = 5;
bool   gHalted = false;
string gConn = "ещё не было опроса", gLastErr = "нет", gLastPoll = "—";

struct ClosedDeal { ulong deal; long pos; double price, profit, vol; long reason; };

int OnInit()
{
   trade.SetExpertMagicNumber(InpMagic);
   trade.SetDeviationInPoints(InpSlippage);
   EventSetTimer(MathMax(2, InpPollSec));
   Print("FVG bridge v2 started: ", InpUrl);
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
   Comment("FVG Bybit Bridge v2 · счёт ", AccountInfoInteger(ACCOUNT_LOGIN), " (", kind, ")\n",
           "Связь с приложением: ", gConn, " · последний опрос ", gLastPoll, "\n",
           "Алготорговля: ", (AlgoAllowed() ? "включена" : "ВЫКЛЮЧЕНА — нажмите «Алготорговля» на панели"), "\n",
           "Стоп всё: ", (gHalted ? "ДА" : "нет"), " · риск ", DoubleToString(gRisk, 2), "% · макс. сделок ", gMaxOpen, "\n",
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
      if(Report(oid, "closed", IntegerToString(list[k].pos), list[k].price, list[k].vol, "closed", extra)) GlobalVariableSet(mark, 1);
   }
}

void OnTimer()
{
   bool dd = DailyLossHit();
   string url = InpUrl + "/api/ea/poll?token=" + UrlEncode(InpToken) + "&account=" + IntegerToString(AccountInfoInteger(ACCOUNT_LOGIN)) +
                "&balance=" + DoubleToString(AccountInfoDouble(ACCOUNT_BALANCE), 2) + "&equity=" + DoubleToString(AccountInfoDouble(ACCOUNT_EQUITY), 2) +
                "&dd=" + (dd ? "1" : "0") + "&ver=2&mode=" + AccountKind() + "&algo=" + (AlgoAllowed() ? "1" : "0") +
                "&cur=" + UrlEncode(AccountInfoString(ACCOUNT_CURRENCY)) + "&server=" + UrlEncode(AccountInfoString(ACCOUNT_SERVER)) +
                "&company=" + UrlEncode(AccountInfoString(ACCOUNT_COMPANY)) + "&lev=" + IntegerToString(AccountInfoInteger(ACCOUNT_LEVERAGE)) +
                "&err=" + UrlEncode(gLastErr == "нет" ? "" : gLastErr) + "&open_pos=" + OpenPositions() + "&open_ord=" + PendingOrders();
   string resp = Http("GET", url, "");
   if(resp == "") { ShowStatus(); return; }
   gConn = "OK";
   gLastPoll = TimeToString(TimeLocal(), TIME_SECONDS);
   string lines[];
   int n = StringSplit(resp, '\n', lines);
   for(int i = 0; i < n; i++)
   {
      string f[];
      int k = StringSplit(lines[i], '|', f);
      if(k < 2) continue;
      if(f[0] == "CFG" && k >= 5) { gRisk = StringToDouble(f[1]); gMaxOpen = (int)StringToInteger(f[2]); gDailyLoss = StringToDouble(f[3]); gHalted = f[4] == "1"; }
      else if(f[0] == "ORDER" && k >= 8) DoOrder(f);
      else if(f[0] == "MANAGE" && k >= 3) Manage(f[1], StringToDouble(f[2]));
      else if(f[0] == "CMD" && k >= 4)
      {
         CloseOid(f[2], f[3] == "closeall");
         Report(f[1], "cmd_done", "", 0, 0, f[3]);
      }
   }
   ReportClosed();
   ShowStatus();
}
