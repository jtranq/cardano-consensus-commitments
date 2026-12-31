{-# LANGUAGE DataKinds #-}
{-# LANGUAGE OverloadedStrings #-}
{-# LANGUAGE TypeApplications #-}

-- Test-only differential driver. The proof producer supplies the issuer row.
-- The consensus package decodes each header and carries its OWN Praos state.
module PraosOracle (checkPraos) where

import qualified Cardano.Crypto.Hash as Hash
import Cardano.Ledger.BaseTypes
  ( Nonce (..), ProtVer (..), StrictMaybe (..), boundRational
  , mkActiveSlotCoeff, natVersion, nonZero )
import Cardano.Ledger.Binary (decCBOR, decodeFullAnnotator)
import Cardano.Ledger.Coin (Coin (..), CompactForm (CompactCoin))
import Cardano.Ledger.Hashes (VRFVerKeyHash (..))
import Cardano.Ledger.Keys (KeyHash (..), coerceKeyRole, hashKey)
import Cardano.Ledger.State (IndividualPoolStake (..), PoolDistr (..))
import Cardano.Protocol.Crypto (StandardCrypto)
import qualified Cardano.Protocol.Praos.BlockHeader as H
import Cardano.Protocol.TPraos.OCert (ocertN)
import Cardano.Slotting.EpochInfo (EpochInfo (..), fixedEpochInfo)
import Cardano.Slotting.Slot (EpochNo (..), EpochSize (..), SlotNo (..), WithOrigin (..))
import Cardano.Slotting.Time (slotLengthFromSec)
import Codec.CBOR.Decoding (Decoder, decodeBool, decodeBytes, decodeListLen, decodeWord64)
import Codec.CBOR.Read (deserialiseFromBytes)
import Control.Monad (foldM, replicateM, unless, when)
import Control.Monad.Except (runExcept)
import qualified Data.ByteString as B
import qualified Data.ByteString.Lazy as L
import Data.Either (isLeft)
import qualified Data.Map.Strict as Map
import Data.Ratio ((%))
import Data.Word (Word64)
import Ouroboros.Consensus.Protocol.Abstract
  ( ConsensusProtocol (tickChainDepState, updateChainDepState), SecurityParam (..) )
import Ouroboros.Consensus.Protocol.Praos
  ( ConsensusConfig (PraosConfig), Praos, PraosParams (..), PraosState (..) )
import Ouroboros.Consensus.Protocol.Praos.Common (MaxMajorProtVer (..))
import Ouroboros.Consensus.Protocol.Praos.Views (HeaderView (..), PraosLedgerView (..))

data Row = Row B.ByteString Word64 Word64 B.ByteString [B.ByteString]

type Start = ([B.ByteString], [(B.ByteString, Word64)])

input :: Decoder s (Bool, Start, [Row])
input = do
  arity 4
  historical <- decodeBool
  arity 5
  nonces <- replicateM 5 decodeBytes
  counters <- decodeListLen >>= flip replicateM counter
  rows <- decodeListLen >>= flip replicateM row
  pure (historical, (nonces, counters), rows)
 where
  arity n = decodeListLen >>= \m -> unless (n == m) (fail "oracle row length")
  counter = arity 2 >> ((,) <$> decodeBytes <*> decodeWord64)
  row = do
    arity 9
    Row <$> decodeBytes <*> decodeWord64 <*> decodeWord64 <*> decodeBytes
        <*> replicateM 5 decodeBytes

-- Only epoch number and first slot are queried in these Praos transitions.
-- Historical rows cover just epoch 640, following the Byron/Shelley offset.
config :: Bool -> ConsensusConfig (Praos StandardCrypto)
config historical = PraosConfig params info
 where
  choose a b = if historical then a else b
  known value = maybe (error "invalid fixture constant") id value
  params = PraosParams
    { praosSlotsPerKESPeriod = choose 129600 10000
    , praosLeaderF = mkActiveSlotCoeff (known (boundRational (choose (1 % 20) (1 % 2))))
    , praosSecurityParam = SecurityParam (known (nonZero (choose 2160 15)))
    , praosMaxKESEvo = choose 62 60
    , praosMaxMajorPV = MaxMajorProtVer (natVersion @12)
    , praosRandomnessStabilisationWindow = choose 172800 120
    }
  base = fixedEpochInfo (EpochSize (choose 432000 300)) (slotLengthFromSec 1)
  info
    | historical = base
        { epochInfoEpoch_ = \(SlotNo s) -> pure (EpochNo (639 + (s - 190684800) `div` 432000))
        , epochInfoFirst_ = \(EpochNo e) -> pure (SlotNo (190684800 + (e - 639) * 432000))
        }
    | otherwise = base

bytes :: Nonce -> B.ByteString
bytes NeutralNonce = B.empty
bytes (Nonce n) = Hash.hashToBytes n

step :: Bool -> PraosState -> Row -> IO PraosState
step historical before (Row raw amount total vrf expected) = do
  hdr <- either (fail . show) pure $
    decodeFullAnnotator (natVersion @10) "Praos oracle" decCBOR (L.fromStrict raw)
      :: IO (H.Header StandardCrypto)
  key <- maybe (fail "VRF digest") pure (Hash.hashFromBytes vrf)
  denom <- maybe (fail "zero total") pure (nonZero (Coin (toInteger total)))
  let body = H.headerBody hdr
      slot = H.hbSlotNo body
      issuer = hashKey (H.hbVk body)
      cert = H.hbOCert body
      issue = ocertN cert
      view = HeaderView (H.hbPrev body) (H.hbVk body) (H.hbVrfVk body)
               (H.hbVrfRes body) cert slot body (H.headerSig hdr)
      stake = IndividualPoolStake (toInteger amount % toInteger total)
                (CompactCoin amount) (VRFVerKeyHash key) SNothing
      pd = PoolDistr (Map.singleton (coerceKeyRole issuer) stake) denom
      lv = PraosLedgerView pd 1100 (if historical then 90112 else 65536)
             (ProtVer (natVersion @10) 0)
      state = before
      cfg = config historical
      apply st = runExcept (updateChainDepState cfg view slot (tickChainDepState cfg lv slot st))
  after <- either (fail . show) pure (apply state)
  let actual = map (\f -> bytes (f after))
        [ praosStateEpochNonce, praosStateEvolvingNonce, praosStateCandidateNonce
        , praosStateLabNonce, praosStateLastEpochBlockNonce ]
  unless (actual == expected && Map.lookup issuer (praosStateOCertCounters after) == Just issue)
    (fail ("Praos state divergence at " ++ show slot))
  when (praosStateLastSlot state == startSlot historical) $ do
    let stale = state {praosStateOCertCounters = Map.singleton issuer (issue + 1)}
        wrongNonce = state { praosStateEpochNonce = NeutralNonce
                           , praosStateCandidateNonce = NeutralNonce }
    unless (isLeft (apply stale) && isLeft (apply wrongNonce))
      (fail "negative consensus control accepted")
  pure after

startSlot :: Bool -> WithOrigin SlotNo
startSlot historical = if historical then At (SlotNo 191116786) else Origin

decodeNonce :: B.ByteString -> IO Nonce
decodeNonce raw
  | B.null raw = pure NeutralNonce
  | otherwise = maybe (fail "nonce width") (pure . Nonce) (Hash.hashFromBytes raw)

checkPraos :: IO ()
checkPraos = do
  payload <- L.getContents
  (rest, (historical, (nonces, counters), rows)) <-
    either (fail . show) pure (deserialiseFromBytes input payload)
  unless (L.null rest && not (null rows)) (fail "incomplete oracle input")
  [eta, evolving, candidate, lab, previous] <- mapM decodeNonce nonces
  let entry (key, n) = do
        digest <- maybe (fail "issuer width") pure (Hash.hashFromBytes key)
        pure (KeyHash digest, n)
  table <- Map.fromList <$> mapM entry counters
  let state = PraosState (startSlot historical) table evolving candidate eta eta lab previous
  _ <- foldM (step historical) state rows
  putStrLn ("Praos tick/update, counter and five nonces matched for " ++ show (length rows) ++ " headers")
