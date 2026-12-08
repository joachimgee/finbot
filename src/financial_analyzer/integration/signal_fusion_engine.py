"""Signal Fusion Engine - Integrated Multi-Source Signal Generation

Fusionne les signaux de TOUS les modules disponibles:
- Features techniques (TechnicalFeatureEngine)
- Features fondamentales (FundamentalFeatureEngine)
- Sentiment en temps réel (RealtimeSentimentPipeline)
- Prédictions LSTM (LSTMPredictor)
- ML factor scoring (SentimentFactorEngine, NewsSignalGenerator)
- RL signals (RLTradingPipeline)

Architecture:
    1. Collecte données multi-sources en parallèle
    2. Score chaque source indépendamment
    3. Fusion pondérée bayésienne
    4. Sortie signal composite + confiance

Author: FinBot Professional Edition
Date: 2025-11-24
Version: 1.0.0
"""
from __future__ import annotations

import warnings
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from financial_analyzer.utils.helpers import get_logger

logger = get_logger(__name__)


@dataclass
class SignalComponent:
    """Composante individuelle d'un signal multi-source."""
    
    source: str  # 'technical', 'fundamental', 'sentiment', 'ml_lstm', 'ml_factor', 'rl'
    score: float  # [-1, 1] ou [0, 1] normalisé
    confidence: float  # [0, 1]
    weight: float = 1.0  # Poids relatif dans fusion finale
    metadata: Dict = field(default_factory=dict)
    timestamp: datetime = field(default_factory=datetime.now)


@dataclass
class FusedSignal:
    """Signal fusionné final avec décomposition."""
    
    symbol: str
    composite_score: float  # [-1, 1] ou [0, 1]
    confidence: float  # [0, 1]
    components: List[SignalComponent]
    timestamp: datetime = field(default_factory=datetime.now)
    
    def to_dict(self) -> Dict:
        """Export vers dict pour CSV/JSON."""
        result = {
            'symbol': self.symbol,
            'composite_score': self.composite_score,
            'confidence': self.confidence,
            'timestamp': self.timestamp.isoformat()
        }
        # Ajouter composantes individuelles
        for comp in self.components:
            result[f'{comp.source}_score'] = comp.score
            result[f'{comp.source}_confidence'] = comp.confidence
        return result


class SignalFusionEngine:
    """Moteur de fusion multi-sources pour signaux de trading.
    
    Intègre TOUS les modules disponibles dans FinBot:
    - Technical features (20+ indicateurs)
    - Fundamental features (40+ ratios)
    - Sentiment (Twitter, Reddit, News, FinBERT)
    - LSTM predictions (deep learning)
    - ML factor models (news signals, events)
    - RL agents (trained policies)
    
    Fusion bayésienne avec gestion gracieuse des échecs.
    
    Attributes:
        source_weights: Poids relatifs de chaque source (normalisés à 1.0)
        min_sources: Nombre minimum de sources pour signal valide
        cache: Cache des signaux récents (évite recalcul)
        fallback_mode: Si True, continue même si certains modules échouent
    """
    
    # Seules les sources VALIDÉES votent par défaut (docs/research/VALIDATION_2026-12.md) :
    # - momentum_12_1 : IC +0,0185, t Newey-West +4,39 (2017-2026, 500 titres PIT).
    # - technical : IC NÉGATIF (-0,0093, t -3,05) et dégrade le momentum -> 0.
    # - sentiment : non testable faute d'historique de news -> 0 tant que non validé.
    # Une source n'est calculée que si son poids est > 0 (opt-in explicite).
    DEFAULT_WEIGHTS = {
        'momentum_12_1': 1.0,
    }

    # Sources sans implémentation réelle (constantes / proxy déguisé). Elles
    # s'ABSTIENNENT toujours : elles ne doivent jamais voter dans la décision
    # tant qu'elles n'ont pas passé le portail de validation OOS.
    PLACEHOLDER_SOURCES = ('fundamental', 'ml_lstm', 'ml_factor', 'rl')

    # 12-1 momentum : rendement de t-252 à t-21 (séances).
    MOMENTUM_LOOKBACK = 252
    MOMENTUM_SKIP = 21
    
    def __init__(
        self,
        source_weights: Optional[Dict[str, float]] = None,
        min_sources: int = 2,
        fallback_mode: bool = True,
        cache_ttl_minutes: int = 15,
        weighting_history: Optional[pd.DataFrame] = None,
        auto_reweight: bool = True,
    ):
        """
        Initialize fusion engine.
        
        Args:
            source_weights: Custom weights per source (auto-normalized)
            min_sources: Minimum sources required for valid signal
            fallback_mode: Continue if some sources fail
            cache_ttl_minutes: Cache lifetime
            weighting_history: Historique des retours par source pour réallocation evidence-based
            auto_reweight: Si True et history fourni, recalcule les poids
        """
        self.source_weights = dict(source_weights or self.DEFAULT_WEIGHTS)
        stub_weighted = [
            k for k in self.PLACEHOLDER_SOURCES if self.source_weights.get(k, 0) > 0
        ]
        if stub_weighted:
            logger.warning(
                f"Placeholder sources {stub_weighted} have no real implementation: "
                "they abstain and their weight is dropped."
            )
        for k in self.PLACEHOLDER_SOURCES:
            self.source_weights.pop(k, None)
        # Normaliser poids
        total = sum(self.source_weights.values())
        if total > 0:
            self.source_weights = {k: v / total for k, v in self.source_weights.items()}
        
        self.min_sources = min_sources
        self.fallback_mode = fallback_mode
        self.cache_ttl_minutes = cache_ttl_minutes
        self.cache: Dict[str, Tuple[FusedSignal, datetime]] = {}
        
        # Initialize sub-engines (lazy loading)
        self._technical_engine = None
        self._fundamental_engine = None
        self._sentiment_pipeline = None
        self._lstm_predictor = None
        self._ml_factor_engine = None
        self._rl_pipeline = None
        
        # Evidence-based reweighting si historique fourni
        if auto_reweight and weighting_history is not None and not weighting_history.empty:
            try:
                from financial_analyzer.integration.weighting_engine import WeightingEngine
                we = WeightingEngine()
                result = we.compute_weights(weighting_history)
                if result.weights:
                    # Mapper seulement sur sources existantes
                    for src, w in result.weights.items():
                        if src in self.source_weights:
                            self.source_weights[src] = w
                    self._renormalize_weights()
                    logger.info(f"✅ Reweighting evidence-based appliqué: {self.source_weights}")
            except Exception as e:
                logger.warning(f"⚠️ Reweighting échoué, utilisation des poids par défaut: {e}")
        logger.info(f"SignalFusionEngine initialized: weights={self.source_weights}, min_sources={self.min_sources}")

    def _renormalize_weights(self) -> None:
        """Ramène la somme des poids à 1 (après reweighting partiel)."""
        total = sum(self.source_weights.values())
        if total > 0:
            self.source_weights = {k: v / total for k, v in self.source_weights.items()}

    def update_weights_from_history(self, history: pd.DataFrame, min_change: float = 0.02) -> Dict[str, float]:
        """Met à jour dynamiquement les poids à partir d'un nouvel historique.

        Args:
            history: DataFrame retours par source.
            min_change: Seuil de changement relatif pour appliquer update (évite churn).

        Returns:
            Nouveau dictionnaire de poids.
        """
        if history is None or history.empty:
            return self.source_weights
        try:
            from financial_analyzer.integration.weighting_engine import WeightingEngine
            result = WeightingEngine().compute_weights(history)
            if not result.weights:
                return self.source_weights
            # Appliquer seulement si changement significatif global
            delta = sum(abs(result.weights.get(k, 0) - self.source_weights.get(k, 0)) for k in self.source_weights)
            if delta < min_change:
                logger.debug("Changement de poids < seuil, pas d'update")
                return self.source_weights
            self.source_weights.update({k: v for k, v in result.weights.items() if k in self.source_weights})
            self._renormalize_weights()
            logger.info(f"🔄 Poids mis à jour dynamiquement: {self.source_weights}")
            return self.source_weights
        except Exception as e:
            logger.warning(f"⚠️ update_weights_from_history échoué: {e}")
            return self.source_weights
    
    def _init_technical_engine(self):
        """Lazy init TechnicalFeatureEngine."""
        if self._technical_engine is None:
            try:
                from financial_analyzer.features.technical import TechnicalFeatureEngine
                # TechnicalFeatureEngine requires OHLCV - will be provided per-call
                self._technical_engine = True  # Mark as available
                logger.info("✅ TechnicalFeatureEngine available")
            except Exception as e:
                logger.warning(f"⚠️  TechnicalFeatureEngine unavailable: {e}")
                self._technical_engine = False
        return self._technical_engine if self._technical_engine not in (None, False) else None
    
    def _init_fundamental_engine(self):
        """Lazy init FundamentalFeatureEngine."""
        if self._fundamental_engine is None:
            try:
                from financial_analyzer.features.fundamental import FundamentalFeatureEngine
                self._fundamental_engine = FundamentalFeatureEngine()
                logger.info("✅ FundamentalFeatureEngine loaded")
            except Exception as e:
                logger.warning(f"⚠️  FundamentalFeatureEngine unavailable: {e}")
                self._fundamental_engine = False
        return self._fundamental_engine if self._fundamental_engine is not False else None
    
    def _init_sentiment_pipeline(self):
        """Lazy init RealtimeSentimentPipeline."""
        if self._sentiment_pipeline is None:
            try:
                from financial_analyzer.sentiment.realtime_pipeline import RealtimeSentimentPipeline
                self._sentiment_pipeline = RealtimeSentimentPipeline(
                    api_keys={},  # Will try to load from env
                    cache_ttl=self.cache_ttl_minutes * 60
                )
                logger.info("✅ RealtimeSentimentPipeline loaded")
            except Exception as e:
                logger.warning(f"⚠️  RealtimeSentimentPipeline unavailable: {e}")
                self._sentiment_pipeline = False
        return self._sentiment_pipeline if self._sentiment_pipeline is not False else None
    
    def _init_lstm_predictor(self):
        """Lazy init LSTMPredictor."""
        if self._lstm_predictor is None:
            try:
                from financial_analyzer.deep_learning.lstm_predictor import LSTMPredictor
                self._lstm_predictor = LSTMPredictor(
                    lookback_window=60,
                    forecast_horizon=5,
                    hidden_units=128,
                    dropout=0.2
                )
                logger.info("✅ LSTMPredictor loaded")
            except Exception as e:
                logger.warning(f"⚠️  LSTMPredictor unavailable: {e}")
                self._lstm_predictor = False
        return self._lstm_predictor if self._lstm_predictor is not False else None
    
    def _init_ml_factor_engine(self):
        """Lazy init ML factor engines (sentiment + news signals)."""
        if self._ml_factor_engine is None:
            try:
                from financial_analyzer.ml.sentiment_factor_engine import SentimentFactorEngine
                self._ml_factor_engine = SentimentFactorEngine()
                logger.info("✅ ML Factor Engine loaded")
            except Exception as e:
                logger.warning(f"⚠️  ML Factor Engine unavailable: {e}")
                self._ml_factor_engine = False
        return self._ml_factor_engine if self._ml_factor_engine is not False else None
    
    def _init_rl_pipeline(self):
        """Lazy init RL trading pipeline."""
        if self._rl_pipeline is None:
            try:
                from financial_analyzer.rl.rl_trading_pipeline import run_rl_pipeline
                self._rl_pipeline = True  # Mark as available (function, not class)
                logger.info("✅ RLTradingPipeline (run_rl_pipeline) loaded")
            except Exception as e:
                logger.warning(f"⚠️  RLTradingPipeline unavailable: {e}")
                self._rl_pipeline = False
        return self._rl_pipeline if self._rl_pipeline not in (None, False) else None
    
    def _get_technical_signal(
        self,
        symbol: str,
        price_data: pd.DataFrame
    ) -> Optional[SignalComponent]:
        """
        Génère signal technique (RSI, MACD, Bollinger, etc.).
        
        Args:
            symbol: Symbole
            price_data: OHLCV dataframe
        
        Returns:
            SignalComponent ou None si échec
        """
        if self.source_weights.get('technical', 0) <= 0:
            return None
        engine_available = self._init_technical_engine()
        if engine_available is None:
            return None
        
        try:
            from financial_analyzer.features.technical import TechnicalFeatureEngine
            # Les barres Alpaca sont en minuscules ; TechnicalFeatureEngine exige
            # Open/High/Low/Close/Volume. (Avant ce correctif, l'appel échouait
            # toujours en silence : la source technique n'a jamais voté.)
            ohlcv = price_data.rename(columns={
                'open': 'Open', 'high': 'High', 'low': 'Low',
                'close': 'Close', 'volume': 'Volume',
            })
            engine = TechnicalFeatureEngine(ohlcv=ohlcv)
            features = engine.calculate_all_features()
            if features.empty:
                return None
            
            # Normalisation simple basée sur indicateurs clés
            latest = features.iloc[-1]
            
            # RSI (oversold/overbought)
            rsi_signal = 0.5
            if 'rsi_14' in latest and np.isfinite(latest['rsi_14']):
                rsi = float(latest['rsi_14'])
                if rsi < 30:
                    rsi_signal = 0.7  # Oversold = buy signal
                elif rsi > 70:
                    rsi_signal = 0.3  # Overbought = sell signal
                else:
                    rsi_signal = 0.5
            
            # MACD histogram
            # Histogramme MACD rapporté au prix (sinon il sature pour tout titre
            # cotant plus de quelques dollars) : ±1 % du prix = signal plein.
            macd_signal = 0.5
            close_last = float(price_data['close'].iloc[-1])
            if 'macd_histogram' in latest and close_last > 0 and np.isfinite(latest['macd_histogram']):
                macd_rel = float(latest['macd_histogram']) / close_last
                macd_signal = 0.5 + float(np.clip(macd_rel * 50, -0.5, 0.5))
            
            # Bollinger position
            bb_signal = 0.5
            if all(k in latest for k in ['bollinger_upper', 'bollinger_lower']):
                close = close_last
                bb_upper = float(latest['bollinger_upper'])
                bb_lower = float(latest['bollinger_lower'])
                bb_range = bb_upper - bb_lower
                if bb_range > 0:
                    position = (close - bb_lower) / bb_range
                    bb_signal = float(np.clip(position, 0, 1))
            
            # Moyenne pondérée
            composite = 0.4 * rsi_signal + 0.3 * macd_signal + 0.3 * bb_signal
            confidence = 0.75  # Indicateurs techniques = fiables mais pas parfaits
            
            return SignalComponent(
                source='technical',
                score=float(composite),
                confidence=confidence,
                weight=self.source_weights.get('technical', 1.0),
                metadata={'rsi_signal': rsi_signal, 'macd_signal': macd_signal, 'bb_signal': bb_signal}
            )
        
        except Exception as e:
            logger.debug(f"Technical signal failed for {symbol}: {e}")
            return None
    
    def _get_momentum_signal(
        self,
        symbol: str,
        price_data: pd.DataFrame
    ) -> Optional[SignalComponent]:
        """Facteur momentum 12-1 (validé OOS sur données réelles Alpaca).

        Rendement entre t-252 et t-21 séances, mappé dans [0, 1] par
        0.5 + 0.5 * tanh(3 * mom) (même transformation que l'ex-LiveTradingPipeline, archivé).
        S'abstient (None) si l'historique est insuffisant : jamais de proxy.
        """
        if self.source_weights.get('momentum_12_1', 0) <= 0:
            return None
        try:
            close = price_data['close'].dropna()
            if len(close) < self.MOMENTUM_LOOKBACK:
                return None
            past = float(close.iloc[-self.MOMENTUM_LOOKBACK])
            recent = float(close.iloc[-self.MOMENTUM_SKIP])
            if past <= 0 or not np.isfinite(past) or not np.isfinite(recent):
                return None
            mom = recent / past - 1.0
            score = 0.5 + 0.5 * float(np.tanh(3.0 * mom))
            return SignalComponent(
                source='momentum_12_1',
                score=score,
                confidence=0.7,
                weight=self.source_weights['momentum_12_1'],
                metadata={'momentum_12_1': mom},
            )
        except Exception as e:
            logger.debug(f"Momentum 12-1 signal failed for {symbol}: {e}")
            return None

    def _get_fundamental_signal(
        self,
        symbol: str,
        fundamental_data: Optional[Dict] = None
    ) -> Optional[SignalComponent]:
        """Placeholder : score constant 0.5. Pas de fondamentaux point-in-time
        disponibles -> aucun signal honnête possible. S'abstient toujours.

        Réactiver uniquement avec une implémentation réelle ayant passé le
        portail de validation OOS (IC t > 2 et Sharpe net > 0).
        """
        return None

    def _get_sentiment_signal(
        self,
        symbol: str,
        lookback_hours: int = 24
    ) -> Optional[SignalComponent]:
        """
        Génère signal sentiment (Twitter, Reddit, News).
        
        Args:
            symbol: Symbole
            lookback_hours: Période d'analyse
        
        Returns:
            SignalComponent ou None si échec
        """
        if self.source_weights.get('sentiment', 0) <= 0:
            return None
        pipeline = self._init_sentiment_pipeline()
        if pipeline is None:
            return None
        
        try:
            # neutral_if_missing=False : pas de données -> abstention (et non un
            # 0.5 constant qui diluerait les vraies sources).
            sentiment_scores = pipeline.get_sentiment(
                [symbol], lookback_hours=lookback_hours, neutral_if_missing=False
            )
            if symbol not in sentiment_scores:
                return None
            
            score = sentiment_scores[symbol]
            # Normaliser de [-1, 1] à [0, 1]
            normalized_score = (score + 1) / 2
            confidence = 0.6  # Sentiment = volatile
            
            return SignalComponent(
                source='sentiment',
                score=float(normalized_score),
                confidence=confidence,
                weight=self.source_weights.get('sentiment', 1.0),
                metadata={'raw_sentiment': score}
            )
        
        except Exception as e:
            logger.debug(f"Sentiment signal failed for {symbol}: {e}")
            return None
    
    def _get_lstm_signal(
        self,
        symbol: str,
        price_data: pd.DataFrame
    ) -> Optional[SignalComponent]:
        """Placeholder : aucun modèle LSTM entraîné (l'ancien code renvoyait un
        proxy momentum 5 jours déguisé). S'abstient toujours.

        Réactiver uniquement avec une implémentation réelle ayant passé le
        portail de validation OOS (IC t > 2 et Sharpe net > 0).
        """
        return None

    def _get_ml_factor_signal(
        self,
        symbol: str
    ) -> Optional[SignalComponent]:
        """Placeholder : score constant 0.5. S'abstient toujours.

        Réactiver uniquement avec une implémentation réelle ayant passé le
        portail de validation OOS (IC t > 2 et Sharpe net > 0).
        """
        return None

    def _get_rl_signal(
        self,
        symbol: str,
        price_data: pd.DataFrame
    ) -> Optional[SignalComponent]:
        """Placeholder : score constant 0.5, aucun agent RL entraîné.
        S'abstient toujours.

        Réactiver uniquement avec une implémentation réelle ayant passé le
        portail de validation OOS (IC t > 2 et Sharpe net > 0).
        """
        return None

    def generate_signal(
        self,
        symbol: str,
        price_data: pd.DataFrame,
        fundamental_data: Optional[Dict] = None,
        use_cache: bool = True
    ) -> Optional[FusedSignal]:
        """
        Génère signal fusionné pour un symbole.
        
        Args:
            symbol: Symbole à analyser
            price_data: DataFrame OHLCV
            fundamental_data: Données fondamentales optionnelles
            use_cache: Utiliser cache si disponible
        
        Returns:
            FusedSignal ou None si échec
        """
        # Check cache
        if use_cache and symbol in self.cache:
            cached_signal, cache_time = self.cache[symbol]
            age_minutes = (datetime.now() - cache_time).total_seconds() / 60
            if age_minutes < self.cache_ttl_minutes:
                logger.debug(f"Using cached signal for {symbol} (age: {age_minutes:.1f}min)")
                return cached_signal
        
        # Collecter signaux de toutes sources
        components: List[SignalComponent] = []
        
        # 0. Momentum 12-1 (facteur validé OOS)
        mom_signal = self._get_momentum_signal(symbol, price_data)
        if mom_signal:
            components.append(mom_signal)

        # 1. Technical
        tech_signal = self._get_technical_signal(symbol, price_data)
        if tech_signal:
            components.append(tech_signal)
        
        # 2. Fundamental
        fund_signal = self._get_fundamental_signal(symbol, fundamental_data)
        if fund_signal:
            components.append(fund_signal)
        
        # 3. Sentiment
        sent_signal = self._get_sentiment_signal(symbol)
        if sent_signal:
            components.append(sent_signal)
        
        # 4. LSTM
        lstm_signal = self._get_lstm_signal(symbol, price_data)
        if lstm_signal:
            components.append(lstm_signal)
        
        # 5. ML Factor
        ml_signal = self._get_ml_factor_signal(symbol)
        if ml_signal:
            components.append(ml_signal)
        
        # 6. RL
        rl_signal = self._get_rl_signal(symbol, price_data)
        if rl_signal:
            components.append(rl_signal)
        
        # Vérifier seuil minimum
        if len(components) < self.min_sources:
            if not self.fallback_mode:
                logger.warning(f"{symbol}: insufficient sources ({len(components)} < {self.min_sources})")
                return None
            else:
                logger.debug(f"{symbol}: using {len(components)} sources (min: {self.min_sources})")
        
        if not components:
            return None
        
        # Fusion bayésienne pondérée par confiance
        weighted_sum = 0.0
        weight_sum = 0.0
        confidence_sum = 0.0
        
        for comp in components:
            effective_weight = comp.weight * comp.confidence
            weighted_sum += comp.score * effective_weight
            weight_sum += effective_weight
            confidence_sum += comp.confidence
        
        if weight_sum == 0:
            return None
        
        composite_score = weighted_sum / weight_sum
        avg_confidence = confidence_sum / len(components)
        
        fused_signal = FusedSignal(
            symbol=symbol,
            composite_score=composite_score,
            confidence=avg_confidence,
            components=components
        )
        
        # Update cache
        self.cache[symbol] = (fused_signal, datetime.now())
        
        return fused_signal
    
    def generate_signals_batch(
        self,
        symbols: List[str],
        price_data_dict: Dict[str, pd.DataFrame],
        fundamental_data_dict: Optional[Dict[str, Dict]] = None,
        progress_callback: Optional[callable] = None
    ) -> pd.DataFrame:
        """
        Génère signaux pour batch de symboles.
        
        Args:
            symbols: Liste symboles
            price_data_dict: Dict {symbol: price_df}
            fundamental_data_dict: Dict {symbol: fundamental_dict}
            progress_callback: Fonction appelée avec (idx, total)
        
        Returns:
            DataFrame avec colonnes: symbol, composite_score, confidence, *_score, *_confidence
        """
        results = []
        
        for idx, symbol in enumerate(symbols):
            if progress_callback and idx % 50 == 0:
                progress_callback(idx, len(symbols))
            
            price_data = price_data_dict.get(symbol)
            if price_data is None or price_data.empty:
                continue
            
            fundamental_data = fundamental_data_dict.get(symbol) if fundamental_data_dict else None
            
            fused_signal = self.generate_signal(symbol, price_data, fundamental_data)
            if fused_signal:
                results.append(fused_signal.to_dict())
        
        if not results:
            return pd.DataFrame()
        
        df = pd.DataFrame(results)
        logger.info(f"Generated {len(df)} fused signals from {len(symbols)} symbols")
        
        return df
    
    def clear_cache(self):
        """Vide le cache de signaux."""
        self.cache.clear()
        logger.info("Signal cache cleared")
    
    def get_stats(self) -> Dict:
        """Retourne statistiques d'utilisation."""
        active_sources = []
        if self.source_weights.get('momentum_12_1', 0) > 0:
            active_sources.append('momentum_12_1')
        if self._technical_engine not in (None, False):
            active_sources.append('technical')
        if self._fundamental_engine not in (None, False):
            active_sources.append('fundamental')
        if self._sentiment_pipeline not in (None, False):
            active_sources.append('sentiment')
        if self._lstm_predictor not in (None, False):
            active_sources.append('ml_lstm')
        if self._ml_factor_engine not in (None, False):
            active_sources.append('ml_factor')
        if self._rl_pipeline not in (None, False):
            active_sources.append('rl')
        
        return {
            'active_sources': active_sources,
            'source_weights': self.source_weights,
            'cache_size': len(self.cache),
            'min_sources': self.min_sources,
            'fallback_mode': self.fallback_mode,
        }
